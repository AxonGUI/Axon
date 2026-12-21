package axon

import (
	"errors"
	"fmt"
	"reflect"
	"sort"
)

// Server 是一个注册到 Host 的控制器。SDK 会为普通 Go 结构体指针自动生成
// 一个（名字默认取类型名），也可以直接实现本接口接入不基于反射的控制器。
type Server interface {
	Name() string
	Methods() []string
	Props() []string
	Call(method string, args []any, kwargs map[string]any) (any, error)
	Get(prop string) (any, error)
	Set(prop string, value any) error
}

// ServerOption 调整 ServerOf 生成的 Server。
type ServerOption func(*serverOptions)

type serverOptions struct {
	name string
}

// WithName 覆盖控制器名（默认是 Go 类型名）。
func WithName(name string) ServerOption {
	return func(o *serverOptions) { o.name = name }
}

// ServerOf 把任意控制器变成 Server：已实现 Server 的直接用，否则按结构体反射。
func ServerOf(controller any, opts ...ServerOption) (Server, error) {
	if server, ok := controller.(Server); ok {
		if server == nil {
			return nil, errors.New("axon: 控制器不能是 nil")
		}
		return server, nil
	}
	var options serverOptions
	for _, opt := range opts {
		opt(&options)
	}
	value := reflect.ValueOf(controller)
	if value.Kind() != reflect.Ptr {
		return nil, fmt.Errorf("axon: 控制器必须传指针（*T），拿到 %T", controller)
	}
	for value.Kind() == reflect.Ptr {
		if value.IsNil() {
			return nil, errors.New("axon: 控制器不能是 nil")
		}
		value = value.Elem()
	}
	if value.Kind() != reflect.Struct {
		return nil, fmt.Errorf("axon: 控制器必须是结构体（或结构体指针），拿到 %s", value.Kind())
	}
	targets, err := indexTargets(value)
	if err != nil {
		return nil, err
	}
	if targets == nil {
		return nil, errors.New("axon: 控制器没有可暴露的方法或字段")
	}
	name := value.Type().Name()
	if options.name != "" {
		name = options.name
	}
	return &reflectServer{name: name, targets: targets}, nil
}

type reflectServer struct {
	name    string
	targets map[string]*target
}

func (s *reflectServer) Name() string { return s.name }

func (s *reflectServer) Methods() []string { return s.names(0) }

func (s *reflectServer) Props() []string { return s.names(1) }

func (s *reflectServer) names(kind int) []string {
	out := make([]string, 0, len(s.targets))
	for name, t := range s.targets {
		if t.kind == kind {
			out = append(out, name)
		}
	}
	sort.Strings(out)
	return out
}

func (s *reflectServer) Call(method string, args []any, kwargs map[string]any) (any, error) {
	t, ok := s.targets[method]
	if !ok || t.kind != 0 {
		return nil, &protocolError{"method_not_found", method}
	}
	return t.callValue(args, kwargs)
}

func (s *reflectServer) Get(prop string) (any, error) {
	t, ok := s.targets[prop]
	if !ok {
		return nil, &protocolError{"property_not_found", prop}
	}
	if t.kind != 1 {
		return nil, &protocolError{"property_is_method", prop}
	}
	return t.getValue()
}

func (s *reflectServer) Set(prop string, value any) error {
	t, ok := s.targets[prop]
	if !ok {
		return &protocolError{"property_not_found", prop}
	}
	if t.kind != 1 {
		return &protocolError{"property_is_method", prop}
	}
	return t.setValue(value)
}
