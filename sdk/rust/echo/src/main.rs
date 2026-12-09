use axon_controller as axon;

struct Echo {
    total: i32,
}

#[axon::controller]
impl Echo {
    #[axon]
    fn add(&self, a: i32, b: i32) -> i32 {
        a + b
    }
    #[axon(name = "echo")]
    fn echo_text(&self, text: String) -> String {
        format!("remote:{text}")
    }
    #[axon]
    fn kw(&self, text: String) -> String {
        text
    }
    #[axon]
    fn slow(&self, ms: u64) -> String {
        std::thread::sleep(std::time::Duration::from_millis(ms));
        "done".into()
    }
    #[axon]
    fn get_total(&self) -> i32 {
        self.total
    }
    #[axon(get = "total")]
    fn total(&self) -> i32 {
        self.total
    }
    #[axon(set = "total")]
    fn set_total(&mut self, value: i32) {
        self.total = value;
    }
    #[axon]
    fn boom(&self) -> Result<(), axon::InvokeError> {
        Err(axon::InvokeError::typed("RangeError", "remote-boom"))
    }
}

fn main() {
    std::process::exit(axon::serve(vec![Box::new(Echo { total: 0 })]));
}
