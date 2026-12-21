// \0rolldown/runtime.js
var e = Object.create, t = Object.defineProperty, n = Object.getOwnPropertyDescriptor, r = Object.getOwnPropertyNames, i = Object.getPrototypeOf, a = Object.prototype.hasOwnProperty, o = (e, t) => () => (t || (e((t = { exports: {} }).exports, t, t.exports), e = null), t.exports), s = (e, i, o, s) => {
	if (i && typeof i == "object" || typeof i == "function") for (let c of r(i)) !a.call(e, c) && c !== o && (s = n(i, c), t(e, c, {
		get: s && s.get && !s.configurable ? s.get : () => i[c],
		enumerable: !s || s.enumerable
	}));
	return e;
}, c = (n, r, o) => (o = n == null ? {} : e(i(n)), s(r || !n || !n.__esModule || !a.call(n, "default") ? t(o, "default", {
	value: n,
	enumerable: !0
}) : o, n)), l = /* @__PURE__ */ o(((e, t) => {
	function n(e, t) {
		for (let n in t) Object.defineProperty(e, n, {
			value: t[n],
			enumerable: !0,
			configurable: !0
		});
		return e;
	}
	t.exports = function(e, t, r) {
		if (!e || typeof e == "string") throw TypeError("Please pass an Error to err-code");
		r ||= {}, typeof t == "object" && (r = t, t = void 0), t != null && (r.code = t);
		try {
			return n(e, r);
		} catch {
			r.message = e.message, r.stack = e.stack;
			let t = function() {};
			return t.prototype = Object.create(Object.getPrototypeOf(e)), n(new t(), r);
		}
	};
})), ee = /* @__PURE__ */ o(((e, t) => {
	function n(e, t) {
		typeof t == "boolean" && (t = { forever: t }), this._originalTimeouts = JSON.parse(JSON.stringify(e)), this._timeouts = e, this._options = t || {}, this._maxRetryTime = t && t.maxRetryTime || 1e400, this._fn = null, this._errors = [], this._attempts = 1, this._operationTimeout = null, this._operationTimeoutCb = null, this._timeout = null, this._operationStart = null, this._options.forever && (this._cachedTimeouts = this._timeouts.slice(0));
	}
	t.exports = n, n.prototype.reset = function() {
		this._attempts = 1, this._timeouts = this._originalTimeouts;
	}, n.prototype.stop = function() {
		this._timeout && clearTimeout(this._timeout), this._timeouts = [], this._cachedTimeouts = null;
	}, n.prototype.retry = function(e) {
		if (this._timeout && clearTimeout(this._timeout), !e) return !1;
		var t = (/* @__PURE__ */ new Date()).getTime();
		if (e && t - this._operationStart >= this._maxRetryTime) return this._errors.unshift(/* @__PURE__ */ Error("RetryOperation timeout occurred")), !1;
		this._errors.push(e);
		var n = this._timeouts.shift();
		if (n === void 0) {
			if (this._cachedTimeouts) this._errors.splice(this._errors.length - 1, this._errors.length), this._timeouts = this._cachedTimeouts.slice(0), n = this._timeouts.shift();
			else return !1;
		}
		var r = this, i = setTimeout(function() {
			r._attempts++, r._operationTimeoutCb && (r._timeout = setTimeout(function() {
				r._operationTimeoutCb(r._attempts);
			}, r._operationTimeout), r._options.unref && r._timeout.unref()), r._fn(r._attempts);
		}, n);
		return this._options.unref && i.unref(), !0;
	}, n.prototype.attempt = function(e, t) {
		this._fn = e, t && (t.timeout && (this._operationTimeout = t.timeout), t.cb && (this._operationTimeoutCb = t.cb));
		var n = this;
		this._operationTimeoutCb && (this._timeout = setTimeout(function() {
			n._operationTimeoutCb();
		}, n._operationTimeout)), this._operationStart = (/* @__PURE__ */ new Date()).getTime(), this._fn(this._attempts);
	}, n.prototype.try = function(e) {
		console.log("Using RetryOperation.try() is deprecated"), this.attempt(e);
	}, n.prototype.start = function(e) {
		console.log("Using RetryOperation.start() is deprecated"), this.attempt(e);
	}, n.prototype.start = n.prototype.try, n.prototype.errors = function() {
		return this._errors;
	}, n.prototype.attempts = function() {
		return this._attempts;
	}, n.prototype.mainError = function() {
		if (this._errors.length === 0) return null;
		for (var e = {}, t = null, n = 0, r = 0; r < this._errors.length; r++) {
			var i = this._errors[r], a = i.message, o = (e[a] || 0) + 1;
			e[a] = o, o >= n && (t = i, n = o);
		}
		return t;
	};
})), te = /* @__PURE__ */ o(((e) => {
	var t = ee();
	e.operation = function(n) {
		return new t(e.timeouts(n), {
			forever: n && n.forever,
			unref: n && n.unref,
			maxRetryTime: n && n.maxRetryTime
		});
	}, e.timeouts = function(e) {
		if (e instanceof Array) return [].concat(e);
		var t = {
			retries: 10,
			factor: 2,
			minTimeout: 1e3,
			maxTimeout: 1e400,
			randomize: !1
		};
		for (var n in e) t[n] = e[n];
		if (t.minTimeout > t.maxTimeout) throw Error("minTimeout is greater than maxTimeout");
		for (var r = [], i = 0; i < t.retries; i++) r.push(this.createTimeout(i, t));
		return e && e.forever && !r.length && r.push(this.createTimeout(i, t)), r.sort(function(e, t) {
			return e - t;
		}), r;
	}, e.createTimeout = function(e, t) {
		var n = t.randomize ? Math.random() + 1 : 1, r = Math.round(n * t.minTimeout * t.factor ** +e);
		return r = Math.min(r, t.maxTimeout), r;
	}, e.wrap = function(t, n, r) {
		if (n instanceof Array && (r = n, n = null), !r) for (var i in r = [], t) typeof t[i] == "function" && r.push(i);
		for (var a = 0; a < r.length; a++) {
			var o = r[a], s = t[o];
			t[o] = function(r) {
				var i = e.operation(n), a = Array.prototype.slice.call(arguments, 1), o = a.pop();
				a.push(function(e) {
					i.retry(e) || (e && (arguments[0] = i.mainError()), o.apply(this, arguments));
				}), i.attempt(function() {
					r.apply(t, a);
				});
			}.bind(t, s), t[o].options = n;
		}
	};
})), u = /* @__PURE__ */ o(((e, t) => {
	t.exports = te();
})), ne = /* @__PURE__ */ o(((e, t) => {
	var n = l(), r = u(), i = Object.prototype.hasOwnProperty;
	function a(e) {
		return e && e.code === "EPROMISERETRY" && i.call(e, "retried");
	}
	t.exports = function(e, t) {
		var i, o;
		return typeof e == "object" && typeof t == "function" && (i = t, t = e, e = i), o = r.operation(t), new Promise(function(t, r) {
			o.attempt(function(i) {
				Promise.resolve().then(function() {
					return e(function(e) {
						throw a(e) && (e = e.retried), n(/* @__PURE__ */ Error("Retrying"), "EPROMISERETRY", { retried: e });
					}, i);
				}).then(t, function(e) {
					a(e) && (e = e.retried, o.retry(e || /* @__PURE__ */ Error())) || r(e);
				});
			});
		});
	};
})), re = /* @__PURE__ */ o(((e, t) => {
	var n = {
		signal: 1,
		propertyUpdate: 2,
		init: 3,
		idle: 4,
		debug: 5,
		invokeMethod: 6,
		connectToSignal: 7,
		disconnectFromSignal: 8,
		setProperty: 9,
		response: 10
	}, r = function(e, t) {
		if (typeof e != "object" || typeof e.send != "function") console.error("The QWebChannel expects a transport object with a send function and onmessage callback property. Given is: transport: " + typeof e + ", transport.send: " + typeof e.send);
		else {
			var r = this;
			this.transport = e, this.send = function(e) {
				typeof e != "string" && (e = JSON.stringify(e)), r.transport.send(e);
			}, this.transport.onmessage = function(e) {
				var t = e.data;
				switch (typeof t == "string" && (t = JSON.parse(t)), t.type) {
					case n.signal:
						r.handleSignal(t);
						break;
					case n.response:
						r.handleResponse(t);
						break;
					case n.propertyUpdate:
						r.handlePropertyUpdate(t);
						break;
					default: console.error("invalid message received:", e.data);
				}
			}, this.execCallbacks = {}, this.execId = 0, this.exec = function(e, t) {
				t ? (r.execId === Number.MAX_VALUE && (r.execId = Number.MIN_VALUE), e.hasOwnProperty("id") ? console.error("Cannot exec message with property id: " + JSON.stringify(e)) : (e.id = r.execId++, r.execCallbacks[e.id] = t, r.send(e))) : r.send(e);
			}, this.objects = {}, this.handleSignal = function(e) {
				var t = r.objects[e.object];
				t ? t.signalEmitted(e.signal, e.args) : console.warn("Unhandled signal: " + e.object + "::" + e.signal);
			}, this.handleResponse = function(e) {
				e.hasOwnProperty("id") ? (r.execCallbacks[e.id](e.data), delete r.execCallbacks[e.id]) : console.error("Invalid response message received: ", JSON.stringify(e));
			}, this.handlePropertyUpdate = function(e) {
				e.data.forEach((e) => {
					var t = r.objects[e.object];
					t ? t.propertyUpdate(e.signals, e.properties) : console.warn("Unhandled property update: " + e.object + "::" + e.signal);
				}), r.exec({ type: n.idle });
			}, this.debug = function(e) {
				r.send({
					type: n.debug,
					data: e
				});
			}, r.exec({ type: n.init }, function(e) {
				for (let t of Object.keys(e)) new i(t, e[t], r);
				for (let e of Object.keys(r.objects)) r.objects[e].unwrapProperties();
				t && t(r), r.exec({ type: n.idle });
			});
		}
	};
	function i(e, t, r) {
		this.__id__ = e, r.objects[e] = this, this.__objectSignals__ = {}, this.__propertyCache__ = {};
		var a = this;
		this.unwrapQObject = function(e) {
			if (e instanceof Array) return e.map((e) => a.unwrapQObject(e));
			if (!(e instanceof Object)) return e;
			if (!e["__QObject*__"] || e.id === void 0) {
				var t = {};
				for (let n of Object.keys(e)) t[n] = a.unwrapQObject(e[n]);
				return t;
			}
			var n = e.id;
			if (r.objects[n]) return r.objects[n];
			if (!e.data) console.error("Cannot unwrap unknown QObject " + n + " without data.");
			else {
				var o = new i(n, e.data, r);
				return o.destroyed.connect(function() {
					r.objects[n] === o && (delete r.objects[n], Object.keys(o).forEach((e) => delete o[e]));
				}), o.unwrapProperties(), o;
			}
		}, this.unwrapProperties = function() {
			for (let e of Object.keys(a.__propertyCache__)) a.__propertyCache__[e] = a.unwrapQObject(a.__propertyCache__[e]);
		};
		function o(e, t) {
			var i = e[0], o = e[1];
			a[i] = {
				connect: function(e) {
					typeof e == "function" ? (a.__objectSignals__[o] = a.__objectSignals__[o] || [], a.__objectSignals__[o].push(e), t || i !== "destroyed" && i !== "destroyed()" && i !== "destroyed(QObject*)" && a.__objectSignals__[o].length == 1 && r.exec({
						type: n.connectToSignal,
						object: a.__id__,
						signal: o
					})) : console.error("Bad callback given to connect to signal " + i);
				},
				disconnect: function(e) {
					typeof e == "function" ? (a.__objectSignals__[o] = (a.__objectSignals__[o] || []).filter(function(t) {
						return t != e;
					}), !t && a.__objectSignals__[o].length === 0 && r.exec({
						type: n.disconnectFromSignal,
						object: a.__id__,
						signal: o
					})) : console.error("Bad callback given to disconnect from signal " + i);
				}
			};
		}
		function s(e, t) {
			var n = a.__objectSignals__[e];
			n && n.forEach(function(e) {
				e.apply(e, t);
			});
		}
		this.propertyUpdate = function(e, t) {
			for (let e of Object.keys(t)) {
				var n = t[e];
				a.__propertyCache__[e] = this.unwrapQObject(n);
			}
			for (let t of Object.keys(e)) s(t, e[t]);
		}, this.signalEmitted = function(e, t) {
			s(e, this.unwrapQObject(t));
		};
		function c(e) {
			var t = e[0], i = e[1], o = t[t.length - 1] === ")" ? i : t;
			a[t] = function() {
				for (var e = [], t, i, s = 0; s < arguments.length; ++s) {
					var c = arguments[s];
					typeof c == "function" ? t = c : e.push(c);
				}
				var l;
				return !t && typeof Promise == "function" && (l = new Promise(function(e, n) {
					t = e, i = n;
				})), r.exec({
					type: n.invokeMethod,
					object: a.__id__,
					method: o,
					args: e
				}, function(e) {
					if (e !== void 0) {
						var n = a.unwrapQObject(e);
						t && t(n);
					} else i && i();
				}), l;
			};
		}
		function l(e) {
			var t = e[0], i = e[1], s = e[2];
			a.__propertyCache__[t] = e[3], s && (s[0] === 1 && (s[0] = i + "Changed"), o(s, !0)), Object.defineProperty(a, i, {
				configurable: !0,
				get: function() {
					var e = a.__propertyCache__[t];
					return e === void 0 && console.warn("Undefined value in property cache for property \"" + i + "\" in object " + a.__id__), e;
				},
				set: function(e) {
					if (e === void 0) console.warn("Property setter for " + i + " called with undefined value!");
					else {
						a.__propertyCache__[t] = e;
						var o = e;
						r.exec({
							type: n.setProperty,
							object: a.__id__,
							property: t,
							value: o
						});
					}
				}
			});
		}
		t.methods.forEach(c), t.properties.forEach(l), t.signals.forEach(function(e) {
			o(e, !1);
		}), Object.assign(a, t.enums);
	}
	i.prototype.toJSON = function() {
		return this.__id__ === void 0 ? {} : {
			id: this.__id__,
			"__QObject*__": !0
		};
	}, typeof t == "object" && (t.exports = { QWebChannel: r });
})), ie = /* @__PURE__ */ c(ne(), 1), ae = re(), d = class {
	name = "qwebchannel";
	available() {
		return typeof window < "u" && !!window.qt;
	}
	connect(e) {
		let t = this;
		return (0, ie.default)(() => new Promise((n) => {
			new ae.QWebChannel(window.qt.webChannelTransport, function(r) {
				Object.assign(e, r.objects), t.target = e, n();
			});
		}), {
			retries: 50,
			minTimeout: 10,
			maxTimeout: 10
		});
	}
	disconnect() {}
	send(e) {
		(this.target?.AxonJSCallHandler)?.onCall(e);
	}
	onSignal(e, t) {
		let n = this.target?.AxonJSCallHandler, r = e === "reply" ? n?.returnReceiverSignal : e === "replyBatch" ? n?.returnReceiverBatchSignal : void 0;
		return r?.connect ? (r.connect(t), () => {
			try {
				r.disconnect(t);
			} catch {}
		}) : () => {};
	}
	target;
}, f = [];
function oe(e) {
	f = Array.isArray(e) ? e.map(String) : [];
}
function se() {
	return f.slice();
}
// lib/AxonHostEnv.ts
function ce(e, t) {
	return {
		web_name: e.web_name,
		host: e.host ?? "unknown",
		caps: Array.isArray(e.caps) ? e.caps.slice() : [],
		supports_codec: e.supports_codec === !0,
		supports_codec_ret: e.supports_codec_ret === !0,
		supports_protocol_version: Number(e.protocol_version ?? 0),
		codec: (e) => {
			t?.("codec", [e]);
		},
		ready: () => {
			t?.("ready", []);
		}
	};
}
// lib/AxonChannel.ts
var p = {}, m = {
	connected: !1,
	objects: []
}, h, g = new d();
function le(e) {
	g = e, h = void 0;
}
function _() {
	return g;
}
function v() {
	return h || (h = (async () => {
		if (!g.available()) return m = {
			connected: !1,
			reason: "no-qt-transport",
			objects: []
		}, m;
		try {
			await g.connect(p), g.envData && (p.AxonEnv = ce(g.envData, (e, t) => {
				g.send({
					call_id: `env-${Date.now()}-${Math.random().toString(36).slice(2)}`,
					controller_id: "AxonEnv",
					type: "call",
					prop: e,
					args: t,
					kwargs: {}
				});
			})), oe(p.AxonEnv?.caps), m = {
				connected: !0,
				objects: Object.keys(p)
			};
		} catch (e) {
			m = {
				connected: !1,
				reason: "retry-exhausted",
				objects: [],
				error: e?.message || String(e)
			}, console.error(`[AxonChannel] ${g.name} 初始化彻底失败。 - 重试次数: 50 - 错误信息: ${m.error}`);
		}
		return m;
	})(), h);
}
function y(e) {
	g.disconnect(), m = {
		connected: !1,
		reason: e,
		objects: []
	};
}
function ue() {
	return m.connected;
}
// node_modules/uuid/dist/stringify.js
var b = [];
for (let e = 0; e < 256; ++e) b.push((e + 256).toString(16).slice(1));
function de(e, t = 0) {
	return (b[e[t + 0]] + b[e[t + 1]] + b[e[t + 2]] + b[e[t + 3]] + "-" + b[e[t + 4]] + b[e[t + 5]] + "-" + b[e[t + 6]] + b[e[t + 7]] + "-" + b[e[t + 8]] + b[e[t + 9]] + "-" + b[e[t + 10]] + b[e[t + 11]] + b[e[t + 12]] + b[e[t + 13]] + b[e[t + 14]] + b[e[t + 15]]).toLowerCase();
}
// node_modules/uuid/dist/rng.js
var fe = /* @__PURE__ */ new Uint8Array(16);
function pe() {
	return crypto.getRandomValues(fe);
}
// node_modules/uuid/dist/v4.js
function me(e, t, n) {
	return !t && !e && crypto.randomUUID ? crypto.randomUUID() : he(e, t, n);
}
function he(e, t, n) {
	e ||= {};
	let r = e.random ?? e.rng?.() ?? pe();
	if (r.length < 16) throw Error("Random bytes length must be >= 16");
	if (r[6] = r[6] & 15 | 64, r[8] = r[8] & 63 | 128, t) {
		if (n ||= 0, n < 0 || n + 16 > t.length) throw RangeError(`UUID byte range ${n}:${n + 15} is out of buffer bounds`);
		for (let e = 0; e < 16; ++e) t[n + e] = r[e];
		return t;
	}
	return de(r);
}
// lib/AxonError.ts
var x = class extends Error {
	code;
	constructor(e, t = {}) {
		super(e), this.name = t.name ?? "AxonError", this.code = t.code ?? "AXON", t.cause !== void 0 && (this.cause = t.cause);
	}
}, S = class extends x {
	constructor(e = "Python 没有在给定时间内返回") {
		super(e, {
			code: "TIMEOUT",
			name: "AxonTimeoutError"
		});
	}
}, C = class extends x {
	constructor(e = "Axon 通道还没有连上，先 await AxonInit()") {
		super(e, {
			code: "NOT_CONNECTED",
			name: "AxonNotConnectedError"
		});
	}
}, w = class extends x {
	constructor(e = "Axon 通道已断开（页面卸载或渲染进程退出），未完成的调用已中止") {
		super(e, {
			code: "CHANNEL_LOST",
			name: "AxonChannelLostError"
		});
	}
}, T = class extends x {
	detail;
	constructor(e, t) {
		let [n, ...r] = String(e).split("\n");
		super(n || "远程调用失败", {
			code: "REMOTE",
			name: "AxonRemoteError",
			cause: t
		}), this.detail = r.join("\n").trim();
	}
}, E = !1, D = 0;
function O(e) {
	D = e;
}
function ge(e) {
	return D >= e;
}
function k(e) {
	E = e;
}
function A() {
	return E;
}
var j = "__axon_gz", M = "__axon_esc";
function N(e) {
	let t = "", n = 32768;
	for (let r = 0; r < e.length; r += n) t += String.fromCharCode.apply(null, Array.from(e.subarray(r, r + n)));
	return btoa(t);
}
function P(e) {
	let t = atob(e), n = new Uint8Array(t.length);
	for (let e = 0; e < t.length; e++) n[e] = t.charCodeAt(e);
	return n;
}
async function F(e) {
	let t = new TextEncoder().encode(e), n = new Blob([t]).stream().pipeThrough(new CompressionStream("gzip"));
	return N(new Uint8Array(await new Response(n).arrayBuffer()));
}
async function I(e) {
	let t = P(e), n = new Blob([t]).stream().pipeThrough(new DecompressionStream("gzip"));
	return await new Response(n).text();
}
async function L(e) {
	if (e.length < 262144) return e;
	let t = await F(e);
	return t.length < e.length * .9 ? { [j]: t } : e;
}
async function R(e) {
	if (typeof e == "string") return L(e);
	if (Array.isArray(e)) {
		let t = [];
		for (let n of e) t.push(await R(n));
		return t;
	}
	if (e && typeof e == "object") {
		if (Object.prototype.hasOwnProperty.call(e, j)) return { [M]: e };
		let t = {};
		for (let n of Object.keys(e)) t[n] = await R(e[n]);
		return t;
	}
	return e;
}
async function z(e) {
	if (Array.isArray(e)) {
		let t = [];
		for (let n of e) t.push(await z(n));
		return t;
	}
	if (e && typeof e == "object") {
		let t = Object.keys(e);
		if (t.length === 1 && t[0] === j && typeof e[j] == "string") return await I(e[j]);
		if (t.length === 1 && t[0] === M) return e[M];
		let n = {};
		for (let r of t) n[r] = await z(e[r]);
		return n;
	}
	return e;
}
// lib/AxonJSCall.ts
var B = {}, V = [], H = !1;
function _e(e = new w()) {
	let t = Object.keys(B);
	V.length = 0;
	for (let n of t) {
		let t = B[n];
		delete B[n];
		try {
			t.reject(e);
		} catch {}
	}
	return t.length;
}
var U = !1;
function ve() {
	if (U || typeof window > "u" || typeof window.addEventListener != "function") return;
	U = !0;
	let e = () => {
		y("page-unloaded"), _e();
	};
	window.addEventListener("pagehide", e), window.addEventListener("beforeunload", e);
}
function ye() {
	if (H) return;
	H = !0;
	let e = () => {
		if (H = !1, V.length === 0) return;
		if (!m.connected) {
			V.length = 0;
			return;
		}
		let e = V.splice(0, V.length);
		Promise.all(e.map(async (e) => {
			if (!e.payload) return e;
			let t = await e.payload;
			return delete e.payload, {
				...e,
				args: t.args,
				kwargs: t.kwargs
			};
		})).then((e) => {
			if (e.length === 0) return;
			let t = _();
			e.length === 1 ? t.send(e[0]) : t.send({ batch: e });
		});
	};
	typeof queueMicrotask == "function" ? queueMicrotask(e) : Promise.resolve().then(e);
}
var W = {
	async init() {
		ve();
		let e = p.AxonJSCallHandler, t = _();
		try {
			e.returnReceiverSignal.disconnect(W.returnReceiver);
		} catch {}
		t.onSignal("reply", W.returnReceiverDecoded);
		try {
			let e = p.AxonEnv, t = Number(e && e.supports_protocol_version) || 0;
			O(t), e && e.supports_codec && t >= 1 ? (k(!0), typeof e.codec == "function" && e.codec(!0)) : e && e.supports_codec && console.warn("[axon] 后端没有 protocol_version（大概率 < 5.8.7），本次不启用大字符串压缩；升级 Python 侧即可消除。");
		} catch {
			O(0), k(!1);
		}
		t.onSignal("replyBatch", W.returnReceiverBatch);
	},
	__call__({ controller_id: e, prop: t, args: n = [], kwargs: r = {}, timeout: i, type: a = "call" }) {
		return new Promise((o, s) => {
			let c = me();
			if (i !== void 0) {
				let e;
				B[c] = {
					resolve: (t) => {
						clearTimeout(e), o(t);
					},
					reject: (t) => {
						clearTimeout(e), s(t);
					}
				}, e = setTimeout(() => W.returnReceiver([
					c,
					"reject",
					new S(`Python 没有在 ${i}ms 内返回`)
				]), i);
			} else B[c] = {
				resolve: o,
				reject: s
			};
			if (!p.AxonJSCallHandler) {
				delete B[c], s(new C());
				return;
			}
			let l = A() ? Promise.all([R(n), R(r)]).then(([e, t]) => ({
				args: e,
				kwargs: t
			})) : null;
			V.push({
				call_id: c,
				web_name: p.AxonEnv.web_name,
				controller_id: e,
				prop: t,
				args: n,
				kwargs: r,
				type: a,
				payload: l
			}), ye();
		});
	},
	call(e) {
		return W.__call__({
			...e,
			type: "call",
			prop: e.func
		});
	},
	setVar({ controller_id: e, var_name: t, value: n, timeout: r }) {
		return W.__call__({
			controller_id: e,
			type: "set",
			args: [n],
			prop: t,
			timeout: r
		});
	},
	getVar({ controller_id: e, var_name: t, timeout: n }) {
		return W.__call__({
			controller_id: e,
			type: "get",
			prop: t,
			timeout: n
		});
	},
	crossCall(e) {
		let { timeout: t, ...n } = e;
		return W.call({
			controller_id: "AxonCrossCallHandler",
			func: "onCall",
			args: [n],
			timeout: t
		});
	},
	returnReceiverBatch(e) {
		for (let t of e) W.returnReceiverDecoded(t);
	},
	async returnReceiverDecoded([e, t, n]) {
		let r = n;
		if (A() && t === "resolve") try {
			r = await z(n);
		} catch (e) {
			typeof console < "u" && console.warn && console.warn("[axon] codec decode failed, raw value passed through:", e), r = n;
		}
		W.returnReceiver([
			e,
			t,
			r
		]);
	},
	returnReceiver([e, t, n]) {
		let r = B[e];
		if (r) {
			if (delete B[e], t === "reject") {
				let e = n instanceof x ? n : new T(typeof n == "string" ? n : JSON.stringify(n ?? "远程调用失败"));
				r.reject(e);
			} else r.resolve(n);
		}
	}
}, G = {}, K = !1, q = function(e) {
	return (t) => {
		let n = e === void 0 ? t.name : e;
		return G[n] = new t(), t;
	};
};
q.get = (e) => {
	let t = G[e];
	if (!t) throw `[AxonController Error] Controller "${e}" not found`;
	return t;
}, q.register = (e, t) => {
	G[e] = t;
}, q.unregister = (e) => {
	delete G[e];
};
var J = {
	async init() {
		let e = p.AxonPYCall;
		if (!e) throw Error("[AxonPYCallHandler] AxonPYCall channel missing");
		try {
			e.onCallSignal.disconnect(J.onCall);
		} catch {}
		e.onCallSignal.connect(J.onCall);
		try {
			e.hasControllerSignal.disconnect(J.hasController);
		} catch {}
		e.hasControllerSignal.connect(J.hasController);
		let t = _();
		typeof t.onInbound == "function" && t.onInbound((e) => {
			J.onCall(e);
		});
		try {
			let e = p.AxonEnv;
			K = !!(e && e.supports_codec_ret && ge(1));
		} catch {
			K = !1;
		}
	},
	async callback(e) {
		let t = e;
		if (K && e.state === "resolve") try {
			t = {
				...e,
				data: await R(e.data)
			};
		} catch {
			t = e;
		}
		p.AxonPYCall.returnReceiver(t);
	},
	hasController({ call_id: e, controller_id: t }) {
		try {
			q.get(t), J.callback({
				call_id: e,
				state: "resolve",
				data: !0
			});
		} catch {
			J.callback({
				call_id: e,
				state: "resolve",
				data: !1
			});
		}
	},
	async onCall(e) {
		try {
			let t = e.args || [], n = e.kwargs || {};
			if (A()) try {
				t = await z(t), n = await z(n);
			} catch {}
			let r = q.get(e.controller_id);
			if (e.type === "set") {
				r[e.prop] = t[0], J.callback({
					call_id: e.call_id,
					state: "resolve",
					data: null
				});
				return;
			}
			let i = r[e.prop];
			if (e.type === "get") {
				J.callback({
					call_id: e.call_id,
					state: "resolve",
					data: i
				});
				return;
			}
			let a = Object.keys(n).length ? [...t, n] : t, o = await i.apply(r, a);
			J.callback({
				call_id: e.call_id,
				state: "resolve",
				data: o
			});
		} catch (t) {
			J.callback({
				call_id: e.call_id,
				state: "reject",
				data: String(t)
			});
		}
	}
}, be = class {
	name;
	value;
	store;
	constructor(e, t, n) {
		this.name = e, this.value = t, this.store = n;
	}
	get() {
		return this.value;
	}
	then(e, t) {
		return Promise.resolve(this.value).then(e, t);
	}
	set(e) {
		this.value !== e && (this.value = e, W.call({
			controller_id: this.store.controller_id,
			func: "set",
			args: [this.name, e]
		}));
	}
	setFromPeer(e) {
		this.value !== e && (this.value = e);
	}
}, Y = class e {
	static AxonStoreMap = /* @__PURE__ */ new Map();
	static shared;
	id;
	store;
	controller_id;
	static init() {
		e.shared = new e("__shared__"), q.register(e.shared.id, e.shared), q.register("JSAxonStoreSyncManager", new xe());
	}
	constructor(t, n = !0) {
		if (e.AxonStoreMap.has(t)) return e.AxonStoreMap.get(t);
		this.id = t, this.controller_id = `__AxonStore_${this.id}__`, this.store = /* @__PURE__ */ new Map(), e.AxonStoreMap.set(t, this), q.register(this.controller_id, this), n && W.call({
			controller_id: "PYAxonStoreSyncManager",
			func: "createStore",
			args: [this.id, p.AxonEnv.web_name]
		});
	}
	prop(e, t) {
		if (this.store.has(e)) return this.store.get(e);
		let n = new be(e, t, this);
		return this.store.set(e, n), n;
	}
	get(e) {
		return this.prop(e).get();
	}
	set(e, t) {
		this.prop(e).set(t);
	}
	setFromPeer(e, t) {
		this.prop(e).setFromPeer(t);
	}
	release() {
		this._release(), W.call({
			controller_id: "PYAxonStoreSyncManager",
			func: "deleteStore",
			args: [this.id, p.AxonEnv.web_name]
		});
	}
	_release() {
		e.AxonStoreMap.delete(this.id), q.unregister(this.controller_id);
	}
}, xe = class {
	createStore(e) {
		return new Y(e), null;
	}
	deleteStore(e) {
		let t = Y.AxonStoreMap.get(e);
		t && t._release();
	}
};
// lib/Axon.ts
function X(e) {
	return e.length === 0 ? { args: [] } : Array.isArray(e[0]) && e.length > 1 ? {
		args: e[0],
		kwargs: e[1],
		timeout: e[2]
	} : { args: e };
}
var Se = new Proxy({}, { get(e, t) {
	if (t !== "then" && typeof t != "symbol") return t === "caps" ? se() : new Proxy({}, {
		get(e, n) {
			if (n === "then" || typeof n == "symbol") return;
			let r = (...e) => W.call({
				controller_id: t,
				func: n,
				...X(e)
			}), i, a = () => (i ||= W.getVar({
				controller_id: t,
				var_name: n
			}), i);
			return r.then = function(e, t) {
				return a().then(e, t);
			}, r.catch = function(e) {
				return a().catch(e);
			}, r.finally = function(e) {
				return a().finally(e);
			}, r;
		},
		set(e, n, r) {
			return typeof n == "symbol" || W.setVar({
				controller_id: t,
				var_name: n,
				value: r
			}), !0;
		}
	});
} }), Ce = "AxonCrossCallHandler";
function Z(e, t) {
	return W.call({
		controller_id: Ce,
		func: "onCall",
		args: [e],
		timeout: t
	});
}
var Q = {
	windows() {
		return Z({ action: "windows" });
	},
	async has(e) {
		return (await Q.windows()).includes(e);
	},
	web(e) {
		return new Proxy({}, { get(t, n) {
			return new Proxy({}, { get(t, r) {
				return (...t) => Z({
					action: "call",
					web_name: e,
					controller_id: n,
					func: r,
					...X(t)
				});
			} });
		} });
	},
	call({ web: e, controller: t, func: n, args: r = [], kwargs: i, timeout: a }) {
		return Z({
			action: "call",
			web_name: e,
			controller_id: t,
			func: n,
			args: r,
			kwargs: i,
			timeout: a
		}, a);
	},
	broadcast({ controller: e, func: t, args: n = [], kwargs: r, timeout: i, exclude: a }) {
		return Z({
			action: "broadcast",
			controller_id: e,
			func: t,
			args: n,
			kwargs: r,
			timeout: i,
			exclude: a
		}, i);
	},
	emit(e, ...t) {
		return Z({
			action: "emit",
			type: e,
			args: t
		});
	},
	emitTo(e, t, ...n) {
		return Z({
			action: "call",
			web_name: e,
			controller_id: "AxonEvent",
			func: "dispatchEvent",
			args: [t, ...n]
		});
	}
}, we = Q, $ = new class {
	__listeners;
	__onceEventListenerMap;
	constructor() {
		this.__listeners = {}, this.__onceEventListenerMap = {};
	}
	on = this.addListener;
	off = this.removeListener;
	addListener(e, t, n) {
		let r = t;
		if ($.__listeners[e] ||= /* @__PURE__ */ new Set(), $.__onceEventListenerMap[e] ||= /* @__PURE__ */ new Map(), $.__listeners[e].has(t) || $.__onceEventListenerMap[e].has(t)) return () => $.removeListener(e, t);
		if (n?.once) {
			let n = t;
			r = (...t) => {
				$.removeListener(e, n), n(...t);
			}, $.__onceEventListenerMap[e].set(n, r);
		}
		return $.__listeners[e].add(r), () => $.removeListener(e, t);
	}
	removeListener(e, t) {
		if (!$.__listeners[e] || !$.__onceEventListenerMap[e]) return;
		let n = $.__onceEventListenerMap[e].get(t);
		n ? ($.__onceEventListenerMap[e].delete(t), $.__listeners[e].delete(n)) : $.__listeners[e].delete(t);
	}
	removeAllListeners(e) {
		$.__listeners[e]?.clear(), $.__onceEventListenerMap[e]?.clear();
	}
	dispatchEvent(e, ...t) {
		$.__listeners[e]?.forEach((n) => {
			try {
				n(...t);
			} catch (t) {
				console.error(`事件监听器执行异常 - 事件类型: ${e}`, t);
			}
		});
	}
	dispatchPYEvent({ type: e, args: t = [], kwargs: n = {} }) {
		return W.call({
			controller_id: "AxonEvent",
			func: "dispatch_event",
			args: [e, ...t],
			kwargs: n
		});
	}
}();
q.register("AxonEvent", $);
// lib/hosts/pywebview.ts
var Te = class {
	name = "pywebview";
	env = {
		web_name: window.__axonWebName ?? "main",
		host: "pywebview",
		protocol_version: 2,
		caps: window.__axonCaps ?? [],
		supports_codec: !0,
		supports_codec_ret: !0
	};
	get envData() {
		return this.env;
	}
	listeners = /* @__PURE__ */ new Map();
	inbound = [];
	installed = !1;
	available() {
		if (typeof window > "u") return !1;
		let e = window.pywebview;
		return !!(e && e.api);
	}
	async connect(e) {
		this.install();
		let t = window.pywebview?.api;
		if (t && typeof t.axon_env == "function") try {
			let e = await t.axon_env();
			e && typeof e == "object" && (this.env = {
				...this.env,
				...e
			});
		} catch {}
		let n = {
			connect() {},
			disconnect() {}
		};
		e.AxonJSCallHandler = {
			returnReceiverSignal: n,
			returnReceiverBatchSignal: n
		}, e.AxonPYCall = {
			onCallSignal: n,
			hasControllerSignal: n,
			returnReceiver(e) {
				let t = window.pywebview?.api;
				t && typeof t.axon_return == "function" && Promise.resolve(t.axon_return(JSON.stringify(e))).catch(() => {});
			}
		};
	}
	send(e) {
		let t = window.pywebview?.api;
		if (!t || typeof t.axon_handle != "function") return;
		if (e && typeof e == "object" && Array.isArray(e.batch)) {
			for (let t of e.batch) this.send(t);
			return;
		}
		let n = () => {
			let e = window;
			e.__axonHandleReplies = (e.__axonHandleReplies || 0) + 1;
		};
		Promise.resolve(t.axon_handle(JSON.stringify(e))).then(n, (e) => {
			n(), typeof console < "u" && console.warn && console.warn("[axon] pywebview 发送失败:", e);
		});
	}
	onInbound(e) {
		return this.install(), this.inbound.push(e), () => {
			this.inbound = this.inbound.filter((t) => t !== e);
		};
	}
	onSignal(e, t) {
		this.install();
		let n = this.listeners.get(e);
		return n || (n = /* @__PURE__ */ new Set(), this.listeners.set(e, n)), n.add(t), () => {
			n.delete(t);
		};
	}
	disconnect() {
		this.listeners.clear();
	}
	install() {
		this.installed || (this.installed = !0, window.__axonInbound = (e) => {
			let t;
			try {
				t = JSON.parse(e);
			} catch {
				return;
			}
			window.__axonInboundCalls = (window.__axonInboundCalls || 0) + 1;
			try {
				for (let e of this.inbound) e(t);
			} catch (e) {
				window.__axonInboundError = String(e);
			}
		}, window.__axonSignal = (e, t) => {
			let n;
			try {
				n = JSON.parse(t);
			} catch {
				return;
			}
			this.listeners.get(e)?.forEach((e) => e(n));
		});
	}
}, Ee = class {
	name = "tauri";
	env = {
		web_name: "MainView",
		host: "tauri",
		protocol_version: 2,
		caps: [],
		supports_codec: !1,
		supports_codec_ret: !1
	};
	get envData() {
		let e = window.__axonHostEnv;
		return e ? {
			...this.env,
			...e
		} : this.env;
	}
	listeners = /* @__PURE__ */ new Map();
	inbound = [];
	installed = !1;
	available() {
		return typeof window > "u" ? !1 : !!window.__TAURI__?.core?.invoke;
	}
	async connect(e) {
		this.install();
		let t = {
			connect() {},
			disconnect() {}
		};
		e.AxonJSCallHandler = {
			returnReceiverSignal: t,
			returnReceiverBatchSignal: t
		}, e.AxonPYCall = {
			onCallSignal: t,
			hasControllerSignal: t,
			returnReceiver(e) {
				let t = window.__TAURI__?.core?.invoke;
				t && Promise.resolve(t("axon_return", { raw: JSON.stringify(e) })).catch(() => {});
			}
		};
	}
	send(e) {
		let t = window.__TAURI__?.core?.invoke;
		t && Promise.resolve(t("axon_handle", { raw: JSON.stringify(e) })).catch((e) => {
			typeof console < "u" && console.warn && console.warn("[axon] tauri 发送失败:", e);
		});
	}
	onInbound(e) {
		return this.install(), this.inbound.push(e), () => {
			this.inbound = this.inbound.filter((t) => t !== e);
		};
	}
	onSignal(e, t) {
		this.install();
		let n = this.listeners.get(e);
		return n || (n = /* @__PURE__ */ new Set(), this.listeners.set(e, n)), n.add(t), () => {
			n.delete(t);
		};
	}
	disconnect() {
		this.listeners.clear();
	}
	install() {
		this.installed || (this.installed = !0, window.__axonInbound = (e) => {
			try {
				let t = JSON.parse(e);
				window.__axonInboundCalls = (window.__axonInboundCalls || 0) + 1;
				for (let e of this.inbound) e(t);
			} catch {}
		}, window.__axonSignal = (e, t) => {
			let n;
			try {
				n = JSON.parse(t);
			} catch {
				return;
			}
			try {
				for (let t of this.listeners.get(e) ?? []) t(n);
			} catch (e) {
				window.__axonSignalError = String(e);
			}
		});
	}
}, De = class {
	name = "mygo";
	env = {
		web_name: "MainView",
		host: "mygo",
		protocol_version: 2,
		caps: [],
		supports_codec: !1,
		supports_codec_ret: !1
	};
	get envData() {
		let e = window.__axonHostEnv;
		return e ? {
			...this.env,
			...e
		} : this.env;
	}
	listeners = /* @__PURE__ */ new Map();
	inbound = [];
	installed = !1;
	available() {
		return typeof window > "u" ? !1 : typeof window.mygo?.call == "function";
	}
	async connect(e) {
		this.install();
		let t = {
			connect() {},
			disconnect() {}
		};
		e.AxonJSCallHandler = {
			returnReceiverSignal: t,
			returnReceiverBatchSignal: t
		}, e.AxonPYCall = {
			onCallSignal: t,
			hasControllerSignal: t,
			returnReceiver(e) {
				typeof window.mygo?.call == "function" && Promise.resolve(window.mygo.call("Axon.Handle", JSON.stringify(e))).catch(() => {});
			}
		};
	}
	send(e) {
		let t = window.mygo?.call;
		typeof t == "function" && Promise.resolve(t("Axon.Handle", JSON.stringify(e))).catch((e) => {
			typeof console < "u" && console.warn && console.warn("[axon] mygo 发送失败:", e);
		});
	}
	onInbound(e) {
		return this.install(), this.inbound.push(e), () => {
			this.inbound = this.inbound.filter((t) => t !== e);
		};
	}
	onSignal(e, t) {
		this.install();
		let n = this.listeners.get(e);
		return n || (n = /* @__PURE__ */ new Set(), this.listeners.set(e, n)), n.add(t), () => {
			n.delete(t);
		};
	}
	disconnect() {
		this.listeners.clear();
	}
	install() {
		this.installed || (this.installed = !0, window.__axonInbound = (e) => {
			try {
				let t = JSON.parse(e);
				window.__axonInboundCalls = (window.__axonInboundCalls || 0) + 1;
				for (let e of this.inbound) e(t);
			} catch {}
		}, window.__axonSignal = (e, t) => {
			let n;
			try {
				n = JSON.parse(t);
			} catch {
				return;
			}
			try {
				for (let t of this.listeners.get(e) ?? []) t(n);
			} catch (e) {
				window.__axonSignalError = String(e);
			}
		});
	}
};
// lib/index.ts
async function Oe() {
	let e = await v(), t = {
		mode: "web",
		connected: e.connected,
		ready: !1,
		reason: e.reason,
		objects: e.objects,
		error: e.error
	};
	return e.connected ? (await J.init(), await W.init(), await Y.init(), await ke(), {
		...t,
		ready: !0,
		mode: "app"
	}) : t;
}
async function ke() {
	let e = p.AxonEnv;
	if (e && typeof e.ready == "function") try {
		await e.ready();
	} catch (e) {
		console.warn("[AxonInit] 通知 Python 前端就绪失败:", e);
	}
}
function Ae() {
	return m.connected && !!je();
}
function je() {
	let e = m.objects;
	return e.includes("AxonEnv") && e.includes("AxonJSCallHandler") && e.includes("AxonPYCall");
}
export { Se as Axon, W as AxonCall, w as AxonChannelLostError, m as AxonChannelStatus, p as AxonChannels, q as AxonController, we as AxonCross, x as AxonError, $ as AxonEvent, Oe as AxonInit, C as AxonNotConnectedError, T as AxonRemoteError, Y as AxonStore, S as AxonTimeoutError, De as MyGoTransport, Te as PyWebviewTransport, d as Pyside6Transport, Ee as TauriTransport, _ as getTransport, v as initChannels, ue as isAxonConnected, Ae as isAxonReady, y as markChannelDisconnected, le as setTransport };
