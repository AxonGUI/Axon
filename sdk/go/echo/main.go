// echo 是 Go SDK 的回显控制器，供一致性套件与示例使用：
//
//	go run ./sdk/go/echo            （在仓库根目录）
//	node core-js/sdk/node/conformance.mjs go run ./sdk/go/echo
package main

import (
	"errors"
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

// Kw 只为验证「Go 控制器收到 kwargs 必须明确拒绝」——正常情况下永远走不到这里。
func (e *Echo) Kw(value any) string { return "kw" }

func (e *Echo) Boom() error { return &RangeError{msg: "remote-boom"} }

func (e *Echo) Slow(ms float64) string {
	time.Sleep(time.Duration(ms) * time.Millisecond)
	return "done"
}

// Get_total 让「设属性后方法读到的值」可被验证（防本地影子属性）。
func (e *Echo) Get_total() float64 { return e.Total }

func main() {
	if err := axon.Serve(&Echo{}); err != nil && !errors.Is(err, nil) {
		panic(err)
	}
}
