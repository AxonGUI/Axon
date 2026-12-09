using System.Collections.Concurrent;
using System.Linq.Expressions;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Axon;

/// <summary>一个进程里挂多个控制器时，用 <see cref="Controller.Serve(object[])"/>。</summary>
public static class Controller
{
    /// <summary>运行一个控制器（名字取类型名）：阻塞到 stdin 关闭。</summary>
    public static int Serve(params object[] controllers) => ServeCore(controllers);

    /// <summary>同 <see cref="Serve"/></summary>
    public static int Run(params object[] controllers) => Serve(controllers);

    private static int ServeCore(object[] controllers)
    {
        if (controllers is null || controllers.Length == 0)
            throw new ArgumentException("Serve() 至少需要一个控制器实例");
        var endpoints = controllers.Select(ControllerInfo.Create).ToList();
        var byName = new Dictionary<string, ControllerInfo>(StringComparer.Ordinal);
        foreach (var endpoint in endpoints)
        {
            if (!byName.TryAdd(endpoint.Name, endpoint))
                throw new ArgumentException($"控制器名重复: {endpoint.Name}");
        }

        WriteHello(endpoints);
        var gate = new object();
        var workers = new List<Task>();
        string? line;
        while ((line = Console.In.ReadLine()) != null)
        {
            if (line.Length == 0) continue;
            var copy = line;
            workers.Add(Task.Run(() => HandleLine(copy, byName, gate)));
            if (workers.Count > 512) workers.RemoveAll(t => t.IsCompleted);
        }
        Task.WaitAll(workers.ToArray());
        return 0;
    }

    private static void WriteHello(IEnumerable<ControllerInfo> endpoints)
    {
        var controllers = new JsonObject();
        foreach (var endpoint in endpoints)
        {
            controllers[endpoint.Name] = new JsonObject
            {
                ["methods"] = new JsonArray(endpoint.Methods.Keys.Select(k => (JsonNode)k).ToArray()),
                ["props"] = new JsonArray(endpoint.Props.Keys.Select(k => (JsonNode)k).ToArray()),
            };
        }
        WriteLine(new JsonObject
        {
            ["op"] = "hello",
            ["type"] = "hello",
            ["protocol"] = 2,
            ["controllers"] = controllers,
        });
    }

    private static void HandleLine(string line, Dictionary<string, ControllerInfo> byName, object gate)
    {
        JsonObject? request = null;
        JsonNode? id = null;
        try
        {
            request = JsonNode.Parse(line) as JsonObject ?? throw new ProtocolError("bad_request", "");
            id = request["id"]?.DeepClone();
            var controller = request["controller"]?.GetValue<string>() ?? "";
            // 只有一个控制器且请求没带 `controller` 时，默认就是它（与 Node / Go / Rust 一致）。
            if (controller.Length == 0 && byName.Count == 1)
                controller = byName.Keys.First();
            if (!byName.TryGetValue(controller, out var endpoint))
                throw new ProtocolError(
                    "unknown_controller",
                    controller.Length == 0 ? $"未指定 controller（进程内 {byName.Count} 个）" : controller);
            var op = request["op"]?.GetValue<string>() ?? "";
            var result = op switch
            {
                "call" => endpoint.Call(
                    request["name"]?.GetValue<string>() ?? "",
                    request["args"] as JsonArray,
                    request["kwargs"] as JsonObject),
                "get" => endpoint.Get(request["name"]?.GetValue<string>() ?? ""),
                "set" => endpoint.Set(
                    request["name"]?.GetValue<string>() ?? "",
                    (request["value"] ?? JsonValue.Create((string?)null))!),
                _ => throw new ProtocolError("unknown_op", op),
            };
            WriteResponse(id, result, gate);
        }
        catch (ProtocolError error)
        {
            WriteError(id, "AxonInvokeError", error.Message, null, gate);
        }
        catch (Exception error)
        {
            var inner = error is TargetInvocationException { InnerException: not null } wrapped
                ? wrapped.InnerException
                : error;
            WriteError(id, Describe.Kind(inner!), inner!.Message, inner!.ToString(), gate);
        }
    }

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = false,
        Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    private static void WriteResponse(JsonNode? id, object? value, object gate)
    {
        var response = new JsonObject { ["id"] = id?.DeepClone(), ["ok"] = true };
        response["value"] = value is null ? null : JsonSerializer.SerializeToNode(value, value.GetType(), JsonOptions);
        WriteLine(response, gate);
    }

    private static void WriteError(JsonNode? id, string type, string message, string? traceback, object gate)
    {
        var error = new JsonObject { ["type"] = type, ["message"] = message };
        if (!string.IsNullOrEmpty(traceback)) error["traceback"] = traceback;
        WriteLine(new JsonObject { ["id"] = id?.DeepClone(), ["ok"] = false, ["error"] = error }, gate);
    }

    private static void WriteLine(JsonObject message, object? gate = null)
    {
        var text = message.ToJsonString(JsonOptions);
        if (gate is null) { Console.Out.WriteLine(text); Console.Out.Flush(); return; }
        lock (gate)
        {
            Console.Out.WriteLine(text);
            Console.Out.Flush();
        }
    }
}

/// <summary>给方法/属性指定控制器里的名字（默认是首字母小写）。</summary>
[AttributeUsage(AttributeTargets.Method | AttributeTargets.Property)]
public sealed class AxonNameAttribute(string name) : Attribute
{
    public string Name { get; } = name;
}

/// <summary>协议级错误：类型固定 AxonInvokeError，message 形如 "kind: name"。</summary>
public sealed class ProtocolError(string kind, string name) : Exception($"{kind}: {name}")
{
    public string Kind { get; } = kind;
    public string Name { get; } = name;
}

internal static class Describe
{
    public static string Kind(Exception error) =>
        error is ProtocolError protocol ? protocol.Kind : error.GetType().Name;
}

internal sealed class ControllerInfo
{
    public required string Name { get; init; }
    public required object Instance { get; init; }
    public required Dictionary<string, MethodInfo> Methods { get; init; }
    public required Dictionary<string, PropertyInfo> Props { get; init; }

    private static readonly Dictionary<Type, ControllerInfo> Cache = new();

    public static ControllerInfo Create(object instance)
    {
        var type = instance.GetType();
        if (Cache.TryGetValue(type, out var cached) && cached.Instance.GetType() == type)
        {
            // 缓存只为了反射表；实例每次重新绑定。
            return new ControllerInfo { Name = cached.Name, Instance = instance, Methods = cached.Methods, Props = cached.Props };
        }

        var methods = new Dictionary<string, MethodInfo>(StringComparer.Ordinal);
        foreach (var method in type.GetMethods(BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly))
        {
            if (method.IsSpecialName || method.GetBaseDefinition().DeclaringType == typeof(object)) continue;
            var name = method.GetCustomAttribute<AxonNameAttribute>()?.Name ?? LowerFirst(method.Name);
            if (!methods.TryAdd(name, method))
                throw new ArgumentException($"{type.Name} 的方法名冲突: {name}");
        }
        var props = new Dictionary<string, PropertyInfo>(StringComparer.Ordinal);
        foreach (var prop in type.GetProperties(BindingFlags.Public | BindingFlags.Instance))
        {
            if (prop.GetIndexParameters().Length > 0) continue;
            var name = prop.GetCustomAttribute<AxonNameAttribute>()?.Name ?? LowerFirst(prop.Name);
            if (methods.ContainsKey(name))
                throw new ArgumentException($"{type.Name} 的字段/方法与属性同名: {name}");
            if (!props.TryAdd(name, prop))
                throw new ArgumentException($"{type.Name} 的属性名冲突: {name}");
        }
        var info = new ControllerInfo { Name = type.Name, Instance = instance, Methods = methods, Props = props };
        Cache[type] = info;
        return info;
    }

    public object? Call(string name, JsonArray? args, JsonObject? kwargs)
    {
        if (!Methods.TryGetValue(name, out var method))
        {
            throw Props.ContainsKey(name)
                ? new ProtocolError("method_not_found", name + "（这是属性，用 get/set）")
                : new ProtocolError("method_not_found", name);
        }
        var parameters = method.GetParameters();
        var values = new object?[parameters.Length];
        var filled = new bool[parameters.Length];
        for (var i = 0; i < parameters.Length; i++)
        {
            if (args is not null && i < args.Count)
            {
                values[i] = Convert(args[i], parameters[i].ParameterType, name);
                filled[i] = true;
            }
            else if (parameters[i].HasDefaultValue)
            {
                values[i] = parameters[i].DefaultValue;
                filled[i] = true;
            }
        }
        if (kwargs is not null)
        {
            foreach (var (key, node) in kwargs)
            {
                var index = Array.FindIndex(parameters, p => string.Equals(p.Name, key, StringComparison.OrdinalIgnoreCase));
                if (index < 0) throw new ProtocolError("kwargs_unknown", key);
                if (filled[index]) throw new ProtocolError("kwargs_duplicate", key);
                values[index] = Convert(node!, parameters[index].ParameterType, name);
                filled[index] = true;
            }
        }
        for (var i = 0; i < parameters.Length; i++)
        {
            if (!filled[i])
                throw new ProtocolError("argument_missing", $"{name}.{parameters[i].Name}");
        }
        try
        {
            return method.Invoke(Instance, values);
        }
        catch (TargetInvocationException wrapped) when (wrapped.InnerException is not null)
        {
            throw wrapped.InnerException;
        }
    }

    public object? Get(string name)
    {
        if (!Props.TryGetValue(name, out var prop))
        {
            throw Methods.ContainsKey(name)
                ? new ProtocolError("property_not_found", name + "（这是方法，用 call）")
                : new ProtocolError("property_not_found", name);
        }
        try { return prop.GetValue(Instance); }
        catch (TargetInvocationException wrapped) when (wrapped.InnerException is not null) { throw wrapped.InnerException; }
    }

    public object? Set(string name, JsonNode value)
    {
        if (!Props.TryGetValue(name, out var prop))
        {
            throw Methods.ContainsKey(name)
                ? new ProtocolError("property_is_method", name)
                : new ProtocolError("property_not_found", name);
        }
        if (prop.SetMethod is null) throw new ProtocolError("property_readonly", name);
        try { prop.SetValue(Instance, Convert(value, prop.PropertyType, name)); }
        catch (TargetInvocationException wrapped) when (wrapped.InnerException is not null) { throw wrapped.InnerException; }
        return null;
    }

    private static object? Convert(JsonNode? node, Type type, string name)
    {
        var target = Nullable.GetUnderlyingType(type) ?? type;
        if (node is null || node.GetValueKind() == JsonValueKind.Null)
        {
            if (type.IsValueType && Nullable.GetUnderlyingType(type) is null)
                throw new ProtocolError("bad_argument", $"{name}: null 不能转成 {target.Name}");
            return null;
        }
        if (node is JsonObject or JsonArray)
        {
            return node.Deserialize(type)
                   ?? throw new ProtocolError("bad_argument", $"{name}: 反序列化失败");
        }
        var raw = node.AsValue();
        var kind = raw.GetValueKind();
        if (target == typeof(string)) return kind == JsonValueKind.String ? raw.GetValue<string>() : raw.ToJsonString();
        if (target == typeof(bool)) return kind == JsonValueKind.True || (kind == JsonValueKind.String && raw.GetValue<string>() is "true");
        if (target == typeof(int) || target == typeof(long) || target == typeof(short) || target == typeof(byte))
        {
            var number = kind switch
            {
                JsonValueKind.Number => raw.GetValue<double>(),
                JsonValueKind.String => double.Parse(raw.GetValue<string>(), System.Globalization.CultureInfo.InvariantCulture),
                _ => throw new ProtocolError("bad_argument", $"{name}: {kind} 不是数字"),
            };
            if (Math.Floor(number) != number)
                throw new ProtocolError("bad_argument", $"{name}: 小数 {number} 不能转成 {target.Name}");
            return System.Convert.ChangeType(number, target, System.Globalization.CultureInfo.InvariantCulture);
        }
        if (target == typeof(double) || target == typeof(float) || target == typeof(decimal))
        {
            var number = kind switch
            {
                JsonValueKind.Number => raw.GetValue<double>(),
                JsonValueKind.String => double.Parse(raw.GetValue<string>(), System.Globalization.CultureInfo.InvariantCulture),
                _ => throw new ProtocolError("bad_argument", $"{name}: {kind} 不是数字"),
            };
            return System.Convert.ChangeType(number, target, System.Globalization.CultureInfo.InvariantCulture);
        }
        if (target.IsEnum)
        {
            return kind == JsonValueKind.String
                ? Enum.Parse(target, raw.GetValue<string>(), true)
                : Enum.ToObject(target, raw.GetValue<long>());
        }
        return raw.Deserialize(target) ?? throw new ProtocolError("bad_argument", $"{name}: 无法转换");
    }

    private static string LowerFirst(string name) =>
        name.Length == 0 ? name : char.ToLowerInvariant(name[0]) + name[1..];
}
