// Axon 的 MyGo 宿主示例：控制器写在应用侧，宿主库负责窗口、协议与回推。
package main

import (
	"fmt"
	"os"
	"strings"

	axonmygo "github.com/AxonGUI/Axon/hosts/go/mygo"
	axon "github.com/AxonGUI/Axon/sdk/go"
	"github.com/egoist/mygo"
)

// Greeter 是演示用控制器（与 Tauri 示例同名同语义）。
type Greeter struct{}

// Greet 说你好。
func (g *Greeter) Greet() string { return "你好，MyGo！这句话来自 Go。" }

// Echo 原样返回。
func (g *Greeter) Echo(text string) string { return text }

// Blob 返回 n 个 x。
func (g *Greeter) Blob(size int) string { return strings.Repeat("x", size) }

// EchoObj 原样返回对象。
func (g *Greeter) Echo_obj(value any) any { return value }

// PingJs 调页面里的 MyJs.ping。
func (g *Greeter) Ping_js() string {
	value, err := axon.JSCall("MyJs", "ping", nil, 5_000_000_000)
	if err != nil {
		return "ERR " + err.Error()
	}
	if s, ok := value.(string); ok {
		return s
	}
	return "?"
}

func envOn(names ...string) bool {
	for _, name := range names {
		if os.Getenv(name) == "1" {
			return true
		}
	}
	return false
}

func main() {
	webRoot := axonmygo.WebRootFromEnv("web")
	controllers := []any{&Greeter{}}
	if os.Getenv("AXON_TEST_CONTROLLER") == "1" {
		controllers = append(controllers, testControllerRef)
	}
	host, err := axonmygo.New(webRoot, controllers...)
	if err != nil {
		fmt.Fprintf(os.Stderr, "Axon MyGo 宿主启动失败: %v\n", err)
		os.Exit(1)
	}
	if spec := os.Getenv("AXON_REMOTE"); spec != "" {
		parts := strings.Fields(spec)
		if len(parts) > 0 {
			names, err := host.Kernel().SpawnRemote(parts[0], parts[1:], nil)
			if err != nil {
				fmt.Fprintf(os.Stderr, "[axon] 远程控制器启动失败: %v\n", err)
			} else {
				fmt.Fprintf(os.Stderr, "[axon] 远程控制器已接入: %v\n", names)
			}
		}
	}
	setTestHost(host)
	if err := host.JSInstall(); err != nil {
		fmt.Fprintf(os.Stderr, "JS 桥启动失败: %v\n", err)
		os.Exit(1)
	}
	page := axonmygo.DefaultPage()
	mygo.App.WhenReady(func() {
		mainWindow := host.OpenWindow(host.MainLabel(), mygo.WindowOptions{
			Title:  "Axon MyGo",
			URL:    page,
			Width:  900,
			Height: 600,
		})
		_ = mainWindow
		if envOn("AXON_MYGO_SECOND", "AXON_TAURI_SECOND") {
			host.OpenWindow("second", mygo.WindowOptions{
				Title:  "Axon MyGo (second)",
				URL:    page,
				Width:  420,
				Height: 260,
			})
		}
		if envOn("AXON_MYGO_BAD", "AXON_TAURI_BAD") {
			host.OpenWindow("bad", mygo.WindowOptions{
				Title:  "Axon MyGo (bad)",
				URL:    "/__axon_missing__.html",
				Width:  320,
				Height: 200,
			})
		}
	})
	if err := mygo.App.Run(); err != nil {
		fmt.Fprintf(os.Stderr, "Axon MyGo 运行失败: %v\n", err)
		os.Exit(1)
	}
}
