"""Rust / Go 双向类型生成的单元测试（纯 Python，不需要编译器）。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from axon.typecodegen.cli import main as cli_main  # noqa: E402
from axon.typecodegen.gogen import render_go  # noqa: E402
from axon.typecodegen.go_extract import extract_go  # noqa: E402
from axon.typecodegen.rust_extract import extract_rust  # noqa: E402
from axon.typecodegen.rustgen import render_rust  # noqa: E402
from axon.typecodegen.tsnode import parse_type  # noqa: E402

RUST_SRC = r'''
use serde::{Deserialize, Serialize};

#[derive(Serialize, Deserialize)]
pub struct Item {
    pub name: String,
    pub count: Option<u32>,
}

struct Shop;

#[axon::controller]
impl Shop {
    #[axon]
    fn add(&self, a: i64, b: i64) -> i64 { a + b }

    #[axon(name = "find")]
    fn find_item(&self, query: String) -> Result<Vec<Item>, String> { Ok(vec![]) }

    #[axon(get = "total")]
    fn total(&self) -> u32 { 0 }

    #[axon(set = "total")]
    fn set_total(&self, value: u32) { let _ = value; }

    fn helper(&self) -> i32 { 1 }
}
'''

GO_SRC = r'''package main

type Greeter struct {
    Prefix string `axon:"prefix"`
    Note string `json:"note"`
}

func (g *Greeter) Greet(name string) string { return name }
func (g *Greeter) Add(a, b int) (int, error) { return a + b, nil }
func (g *Greeter) Find(q string, limit *int) []string { return nil }
func (g *Greeter) hidden() {}

func main() {
    axonmygo.New(webRoot, &Greeter{})
}
'''

JS_SRC = '''import { AxonController } from "axon-gui";

AxonController.register("DocsJS", {
  value: 0,
  mirror(payload: { hello: string }, label?: string): string {
    return label ?? JSON.stringify(payload);
  },
  sleepEcho(ms: number): Promise<number> {
    return Promise.resolve(ms);
  },
  reset(): void {},
});
'''


class TypeNodeTests(unittest.TestCase):
    def test_parse_ts_types(self) -> None:
        self.assertEqual(parse_type("Promise<number>"), {"t": "number"})
        self.assertEqual(parse_type("string[]"), {"t": "array", "of": {"t": "string"}})
        self.assertEqual(parse_type("string | null"), {"t": "union", "of": [{"t": "string"}, {"t": "null"}]})
        obj = parse_type("{ hello: string; n?: number }")
        self.assertEqual(obj["t"], "object")
        self.assertEqual([p["name"] for p in obj["props"]], ["hello", "n"])
        self.assertTrue(obj["props"][1]["optional"])
        self.assertEqual(parse_type("Record<string, boolean>"), {"t": "record", "value": {"t": "boolean"}})


class ExtractTests(unittest.TestCase):
    def test_rust_extract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "main.rs"
            path.write_text(RUST_SRC, encoding="utf-8")
            schema = extract_rust(path)
        controllers = schema["controllers"]
        self.assertEqual([c["id"] for c in controllers], ["Shop"])
        shop = controllers[0]
        methods = {m["name"]: m for m in shop["methods"]}
        self.assertEqual(sorted(methods), ["add", "find"])
        self.assertEqual(methods["add"]["returns"], {"t": "number"})
        self.assertEqual([p["type"]["t"] for p in methods["find"]["params"]], ["string"])
        returns = methods["find"]["returns"]
        self.assertEqual(returns["t"], "array")
        self.assertEqual(returns["of"]["t"], "object")
        self.assertEqual([p["name"] for p in returns["of"]["props"]], ["name", "count"])
        self.assertEqual(returns["of"]["props"][1]["type"]["t"], "union")
        props = {p["name"]: p["type"] for p in shop["properties"]}
        self.assertEqual(props, {"total": {"t": "number"}})

    def test_go_extract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "main.go"
            path.write_text(GO_SRC, encoding="utf-8")
            schema = extract_go(path)
        controllers = schema["controllers"]
        self.assertEqual([c["id"] for c in controllers], ["Greeter"])
        g = controllers[0]
        methods = {m["name"]: m for m in g["methods"]}
        self.assertEqual(sorted(methods), ["add", "find", "greet"])
        self.assertEqual([p["name"] for p in methods["add"]["params"]], ["a", "b"])
        self.assertEqual(methods["add"]["returns"], {"t": "number"})
        self.assertEqual(methods["find"]["params"][1]["type"]["t"], "union")
        props = {p["name"]: p["type"] for p in g["properties"]}
        self.assertEqual(props["prefix"], {"t": "string"})
        self.assertEqual(props["note"], {"t": "string"})
        self.assertIn("prefix", props)


class RenderTests(unittest.TestCase):
    JS = [
        {
            "name": "DocsJS",
            "members": [
                {"kind": "prop", "name": "value", "type": "number"},
                {
                    "kind": "method",
                    "name": "mirror",
                    "ret": "string",
                    "params": [
                        {"name": "payload", "type": "{ hello: string }", "optional": False},
                        {"name": "label", "type": "string", "optional": True},
                    ],
                },
                {"kind": "method", "name": "sleepEcho", "ret": "Promise<number>", "params": [{"name": "ms", "type": "number"}]},
                {"kind": "method", "name": "reset", "ret": "void", "params": []},
            ],
        }
    ]

    def test_rust_client(self) -> None:
        out = render_rust(self.JS)
        self.assertIn("pub fn docs_js(&self) -> DocsJS", out)
        self.assertIn("pub fn value(&self) -> Result<f64, String>", out)
        self.assertIn("pub fn set_value(&self, value: f64) -> Result<(), String>", out)
        self.assertIn("pub fn mirror(&self, payload: serde_json::Value, label: Option<String>) -> Result<String, String>", out)
        self.assertIn('axon_controller::js::call("DocsJS", "mirror", args, DEFAULT_TIMEOUT_MS)', out)
        self.assertIn("pub fn sleep_echo(&self, ms: f64) -> Result<f64, String>", out)
        self.assertIn("pub fn reset(&self) -> Result<(), String>", out)

    def test_go_client(self) -> None:
        out = render_go(self.JS)
        self.assertIn("func ConnectAxonJs() *AxonJsApi", out)
        self.assertIn("func (a *AxonJsApi) DocsJS() *DocsJSApi", out)
        self.assertIn("func (a *DocsJSApi) Value() (float64, error)", out)
        self.assertIn("func (a *DocsJSApi) SetValue(value float64) error", out)
        self.assertIn("func (a *DocsJSApi) Mirror(payload any, label *string) (string, error)", out)
        self.assertIn('axon.JSCall("DocsJS", "mirror", args, axonJsDefaultTimeout)', out)
        self.assertIn("func (a *DocsJSApi) SleepEcho(ms float64) (float64, error)", out)
        self.assertIn("func (a *DocsJSApi) Reset() error", out)


class CliTests(unittest.TestCase):
    def test_all_directions_and_check(self) -> None:
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src-tauri" / "src").mkdir(parents=True)
            (root / "src-tauri" / "src" / "main.rs").write_text(RUST_SRC, encoding="utf-8")
            (root / "host").mkdir()
            (root / "host" / "main.go").write_text(GO_SRC, encoding="utf-8")
            (root / "web" / "src").mkdir(parents=True)
            (root / "web" / "src" / "controller.ts").write_text(JS_SRC, encoding="utf-8")
            (root / "web" / "package.json").write_text("{}", encoding="utf-8")
            os.chdir(root)
            try:
                rc = cli_main(["--only", "all"])
                self.assertEqual(rc, 0)
                ts = (root / "web" / "src" / "axon.generated.ts").read_text(encoding="utf-8")
                self.assertIn("Greeter:", ts)
                self.assertIn("Shop:", ts)
                self.assertIn("add(a: number, b: number): Promise<number>;", ts)
                self.assertTrue((root / "controller" / "js_controllers.py").exists())
                rs = (root / "src-tauri" / "src" / "axon_generated.rs").read_text(encoding="utf-8")
                self.assertIn("pub struct DocsJS;", rs)
                go = (root / "host" / "axon_generated.go").read_text(encoding="utf-8")
                self.assertIn("type DocsJSApi struct{}", go)
                self.assertEqual(cli_main(["--only", "all", "--check"]), 0)
                (root / "web" / "src" / "axon.generated.ts").write_text("stale", encoding="utf-8")
                self.assertEqual(cli_main(["--only", "all", "--check"]), 1)
            finally:
                os.chdir(old)

    def test_auto_only_rust_for_tauri_project(self) -> None:
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src-tauri" / "src").mkdir(parents=True)
            (root / "src-tauri" / "src" / "main.rs").write_text(RUST_SRC, encoding="utf-8")
            (root / "web" / "src").mkdir(parents=True)
            (root / "web" / "src" / "controller.ts").write_text(JS_SRC, encoding="utf-8")
            os.chdir(root)
            try:
                self.assertEqual(cli_main([]), 0)
                self.assertTrue((root / "src-tauri" / "src" / "axon_generated.rs").exists())
                self.assertFalse((root / "host" / "axon_generated.go").exists())
                self.assertFalse((root / "controller" / "js_controllers.py").exists())
            finally:
                os.chdir(old)


    def test_runs_from_web_dir_for_tauri_project(self) -> None:
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src-tauri" / "src").mkdir(parents=True)
            (root / "src-tauri" / "src" / "main.rs").write_text(RUST_SRC, encoding="utf-8")
            (root / "web" / "src").mkdir(parents=True)
            (root / "web" / "src" / "controller.ts").write_text(JS_SRC, encoding="utf-8")
            (root / "web" / "package.json").write_text("{}", encoding="utf-8")
            os.chdir(root / "web")
            try:
                self.assertEqual(cli_main([]), 0)
                self.assertTrue((root / "src-tauri" / "src" / "axon_generated.rs").exists())
                self.assertTrue((root / "web" / "src" / "axon.generated.ts").exists())
                self.assertFalse((root / "web" / "web").exists())
                self.assertEqual(cli_main(["--check"]), 0)
            finally:
                os.chdir(old)


if __name__ == "__main__":
    unittest.main()
