using Axon;

public sealed class RangeError(string message) : Exception(message);

public sealed class Echo
{
    public int Total { get; set; }
    public int Add(int a, int b) => a + b;
    [AxonName("echo")] public string EchoText(string text) => $"remote:{text}";
    public string Kw(string text) => text;
    public string Slow(int ms) { Thread.Sleep(ms); return "done"; }
    public int Get_total() => Total;
    public void Boom() => throw new RangeError("remote-boom");
}

public static class Program { public static int Main() => Controller.Serve(new Echo()); }
