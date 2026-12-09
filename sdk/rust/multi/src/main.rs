use axon_controller as axon;

struct Echo;
#[axon::controller]
impl Echo {
    #[axon]
    fn add(&self, a: i32, b: i32) -> i32 {
        a + b
    }
}

struct Math;
#[axon::controller]
impl Math {
    #[axon]
    fn mul(&self, a: i32, b: i32) -> i32 {
        a * b
    }
}

fn main() {
    std::process::exit(axon::serve(vec![Box::new(Echo), Box::new(Math)]));
}
