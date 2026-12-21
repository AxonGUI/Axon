package axon

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// Remote 是一个用 stdio JSON 行协议通信的远程控制器进程（协议 v2）。
// 宿主 spawn 它，读 hello 得到控制器表，之后按 controller 路由请求；
// 它推上来的 op:"event" 行进 events 队列，由宿主转发给页面。
type Remote struct {
	command     string
	controllers map[string]struct{}
	cmd         *exec.Cmd
	stdin       io.WriteCloser
	mu          sync.Mutex
	pending     map[string]chan map[string]any
	eventsMu    sync.Mutex
	events      []map[string]any
	done        chan struct{}
	closeOnce   sync.Once
	nextID      atomic.Uint64
}

// SpawnRemote 启动子进程并完成 hello 握手。envs 是额外的环境变量。
func SpawnRemote(command string, args []string, envs map[string]string) (*Remote, error) {
	cmd := exec.Command(command, args...)
	cmd.Env = os.Environ()
	for key, value := range envs {
		cmd.Env = append(cmd.Env, key+"="+value)
	}
	cmd.Stderr = os.Stderr
	stdin, err := cmd.StdinPipe()
	if err != nil {
		return nil, fmt.Errorf("启动 %s 失败: %w", command, err)
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		_ = stdin.Close()
		return nil, fmt.Errorf("启动 %s 失败: %w", command, err)
	}
	if err := cmd.Start(); err != nil {
		_ = stdin.Close()
		return nil, fmt.Errorf("启动 %s 失败: %w", command, err)
	}
	reader := bufio.NewReaderSize(stdout, 16*1024*1024)
	helloLine, err := reader.ReadString('\n')
	if err != nil && !errors.Is(err, io.EOF) {
		_ = cmd.Process.Kill()
		return nil, fmt.Errorf("读 %s 的 hello 失败: %w", command, err)
	}
	if strings.TrimSpace(helloLine) == "" {
		_ = cmd.Process.Kill()
		return nil, errors.New("控制器没有发 hello（进程退出？）")
	}
	var hello map[string]any
	if err := json.Unmarshal([]byte(helloLine), &hello); err != nil {
		_ = cmd.Process.Kill()
		return nil, fmt.Errorf("hello 不是 JSON: %w", err)
	}
	if op, _ := hello["op"].(string); op != "hello" {
		_ = cmd.Process.Kill()
		return nil, fmt.Errorf("第一行不是 hello: %s", strings.TrimSpace(helloLine))
	}
	controllers := map[string]struct{}{}
	if items, ok := hello["controllers"].(map[string]any); ok {
		for name := range items {
			controllers[name] = struct{}{}
		}
	}
	remote := &Remote{
		command:     command,
		controllers: controllers,
		cmd:         cmd,
		stdin:       stdin,
		pending:     map[string]chan map[string]any{},
		done:        make(chan struct{}),
	}
	go remote.readLoop(reader)
	return remote, nil
}

func (r *Remote) readLoop(reader *bufio.Reader) {
	defer close(r.done)
	for {
		line, err := reader.ReadString('\n')
		if len(line) > 0 {
			var value map[string]any
			if json.Unmarshal([]byte(strings.TrimSpace(line)), &value) == nil {
				if op, _ := value["op"].(string); op == "event" {
					r.eventsMu.Lock()
					r.events = append(r.events, value)
					r.eventsMu.Unlock()
				} else if id, ok := value["id"].(string); ok {
					r.mu.Lock()
					ch := r.pending[id]
					if ch != nil {
						delete(r.pending, id)
					}
					r.mu.Unlock()
					if ch != nil {
						ch <- value
					}
				}
			}
		}
		if err != nil {
			if errors.Is(err, io.EOF) {
				return
			}
			return
		}
	}
}

// Has 报告远程进程是否声明了该控制器。
func (r *Remote) Has(controller string) bool {
	_, ok := r.controllers[controller]
	return ok
}

// Controllers 返回远程进程声明的控制器名（排序）。
func (r *Remote) Controllers() []string {
	names := make([]string, 0, len(r.controllers))
	for name := range r.controllers {
		names = append(names, name)
	}
	sort.Strings(names)
	return names
}

// TakeEvents 取走并清空事件队列。
func (r *Remote) TakeEvents() []map[string]any {
	r.eventsMu.Lock()
	defer r.eventsMu.Unlock()
	events := r.events
	r.events = nil
	return events
}

// Request 把一条请求转给远程进程（30s 超时），返回解析后的响应对象。
// args/kwargs/value 保持原始 JSON 字节（不在这里做 codec 解码，与 Rust 内核一致）。
func (r *Remote) Request(id, controller, op, name string, args, kwargs, value json.RawMessage) (map[string]any, error) {
	message := map[string]any{
		"id":         id,
		"controller": controller,
		"op":         op,
		"name":       name,
	}
	if len(args) > 0 {
		message["args"] = args
	}
	if len(kwargs) > 0 {
		message["kwargs"] = kwargs
	}
	if op == "set" {
		if len(value) > 0 {
			message["value"] = value
		} else if first := firstArg(args); len(first) > 0 {
			message["value"] = first
		}
	} else if len(value) > 0 {
		message["value"] = value
	}
	line, err := json.Marshal(message)
	if err != nil {
		return nil, err
	}
	ch := make(chan map[string]any, 1)
	r.mu.Lock()
	r.pending[id] = ch
	r.mu.Unlock()
	if _, err := r.stdin.Write(append(line, '\n')); err != nil {
		r.mu.Lock()
		delete(r.pending, id)
		r.mu.Unlock()
		return nil, fmt.Errorf("写给 %s 失败: %w", r.command, err)
	}
	select {
	case reply := <-ch:
		return reply, nil
	case <-r.done:
		r.mu.Lock()
		delete(r.pending, id)
		r.mu.Unlock()
		return nil, fmt.Errorf("%s 已退出", r.command)
	case <-time.After(30 * time.Second):
		r.mu.Lock()
		delete(r.pending, id)
		r.mu.Unlock()
		return nil, fmt.Errorf("%s 在 30s 内没有回包", r.command)
	}
}

func firstArg(args json.RawMessage) json.RawMessage {
	if len(args) == 0 {
		return nil
	}
	var items []json.RawMessage
	if err := json.Unmarshal(args, &items); err != nil || len(items) == 0 {
		return nil
	}
	return items[0]
}

// Close 结束远程子进程。
func (r *Remote) Close() {
	r.closeOnce.Do(func() {
		_ = r.stdin.Close()
		if r.cmd != nil && r.cmd.Process != nil {
			_ = r.cmd.Process.Kill()
		}
		_, _ = r.cmd.Process.Wait()
	})
}
