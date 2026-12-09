using Axon;

public sealed class Echo
{
    public int Add(int a, int b) => a + b;
}

public sealed class Math
{
    public int Mul(int a, int b) => a * b;
}

public static class Program { public static int Main() => Controller.Serve(new Echo(), new Math()); }
