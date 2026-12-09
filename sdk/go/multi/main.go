// 多控制器参考实现：一个进程里同时挂 Echo 与 Math（协议 v2）。
package main

import (
	"fmt"
	"time"

	axon "github.com/AxonGUI/Axon/sdk/go"
)

type RangeError struct{ msg string }

func (e *RangeError) Error() string    { return e.msg }
func (e *RangeError) AxonType() string { return "RangeError" }

type Echo struct {
	Total float64 `axon:"total"`
}

func (e *Echo) Add(a, b float64) float64 { return a + b }

func (e *Echo) Echo(value any) string { return fmt.Sprintf("remote:%v", value) }

func (e *Echo) Boom() error { return &RangeError{msg: "remote-boom"} }

func (e *Echo) Slow(ms float64) string {
	time.Sleep(time.Duration(ms) * time.Millisecond)
	return "done"
}

func (e *Echo) Get_total() float64 { return e.Total }

type Math struct{}

func (Math) Mul(a, b float64) float64 { return a * b }

func main() {
	if err := axon.Serve(&Echo{}, &Math{}); err != nil {
		panic(err)
	}
}
