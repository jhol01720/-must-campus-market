import { useEffect, useState, type FormEvent } from "react";
import { ApiError, post, type User } from "./api";
import { PasswordField } from "./PasswordSettings";
import "./auth.css";

type Purpose = "password" | "login" | "register" | "reset" | "staff";
type Challenge = {
  id: string;
  email: string;
  name: string;
  purpose: Purpose;
  expires: number;
  demoCode?: string;
};
const studentEmail = /^[a-z0-9][a-z0-9._-]{0,63}@student\.must\.edu\.mo$/i;
const emailHint = "请使用 @student.must.edu.mo 学生邮箱。";

function waitTime(seconds: number) {
  return [
    Math.floor(seconds / 3600),
    Math.floor(seconds / 60) % 60,
    seconds % 60,
  ]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
}

function read<T>(key: string, fallback: T): T {
  try {
    return JSON.parse(sessionStorage.getItem(key) ?? "null") ?? fallback;
  } catch {
    return fallback;
  }
}
function save(key: string, value: unknown) {
  try {
    if (value) sessionStorage.setItem(key, JSON.stringify(value));
    else sessionStorage.removeItem(key);
  } catch {
    /* The server also enforces expiry and resend limits. */
  }
}

export function AuthForm({
  mode,
  staff = false,
  testMode = false,
  onSuccess,
  onBusy,
  reloadMode,
}: {
  mode: boolean | null;
  staff?: boolean;
  testMode?: boolean;
  onSuccess: (user: User) => void;
  onBusy: (busy: boolean) => void;
  reloadMode: () => Promise<void>;
}) {
  const scope =
    "mcm.otp." + (testMode ? "test." : "real.") + (staff ? "staff" : "student");
  const [challenge, setChallenge] = useState<Challenge | null>(() => {
    const v = mode ? read<Challenge | null>(scope, null) : null;
    if (v && v.expires > Date.now()) return v;
    if (mode) save(scope, null);
    return null;
  });
  const [purpose, setPurpose] = useState<Purpose>(
    challenge?.purpose ?? (staff ? "staff" : "password"),
  );
  const [email, setEmail] = useState(
    challenge?.email ??
      (staff && testMode ? "test.stuZ@student.must.edu.mo" : ""),
  );
  const [name, setName] = useState(challenge?.name ?? "");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [code, setCode] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [now, setNow] = useState(Date.now);
  const [deadlines, setDeadlines] = useState(() =>
    read<Record<string, number>>(scope + ".resend", {}),
  );
  const address = email.trim().toLowerCase();
  const remaining = Math.max(
    0,
    Math.ceil(((deadlines[address] || 0) - now) / 1000),
  );
  const [passwordLimits, setPasswordLimits] = useState<Record<string, number>>(
    {},
  );
  const locked =
    purpose === "password"
      ? Math.max(0, Math.ceil(((passwordLimits[address] || 0) - now) / 1000))
      : 0;
  const registering = purpose === "register",
    resetting = purpose === "reset";
  const needsCode = mode === true && purpose !== "password";
  const expired = !!challenge && now >= challenge.expires;
  const ticking =
    locked > 0 || (needsCode && (remaining > 0 || (!!challenge && !expired)));
  useEffect(() => {
    if (!ticking) return;
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, [ticking]);
  function wait(seconds: number) {
    const start = Date.now();
    const next = Object.fromEntries(
      Object.entries(deadlines).filter(([, end]) => end > start),
    );
    next[address] = start + seconds * 1000;
    setNow(start);
    setDeadlines(next);
    save(scope + ".resend", next);
  }
  function discard() {
    setCode("");
    setChallenge(null);
    save(scope, null);
    setError("");
    setNotice("");
    setNow(Date.now());
  }
  function change(next: Purpose) {
    if (loading || next === purpose) return;
    discard();
    setPassword("");
    setConfirm("");
    if ((purpose === "register") !== (next === "register")) {
      setEmail("");
      setName("");
    }
    setPurpose(next);
  }
  function busy(value: boolean) {
    setLoading(value);
    onBusy(value);
  }
  async function send() {
    if (loading || remaining) return;
    if (!address || (!staff && !studentEmail.test(address))) {
      setError(staff ? "请填写管理员邮箱" : emailHint);
      return;
    }
    if (registering && !/^[A-Za-z0-9_-]{1,15}$/.test(name)) {
      setError("请先填写站内昵称，可用 1–15 位字母、数字、下划线或短横线。");
      return;
    }
    busy(true);
    setError("");
    setNotice("");
    const start = Date.now();
    try {
      const result = await post<{ challenge_id: string; test_code?: string }>(
        "/auth/challenges",
        {
          purpose,
          email: email.trim(),
          ...(registering ? { username: name } : {}),
        },
      );
      const active = {
        purpose,
        email: email.trim(),
        name,
        id: result.challenge_id,
        expires: start + 300000,
        ...(testMode ? { demoCode: result.test_code } : {}),
      };
      setCode("");
      setChallenge(active);
      save(scope, active);
      wait(60);
    } catch (e) {
      if (e instanceof ApiError && e.retryAfter) wait(e.retryAfter);
      setError(e instanceof Error ? e.message : "验证码发送失败");
    } finally {
      busy(false);
    }
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (loading || locked) return;
    if (needsCode && (!challenge || expired)) {
      await send();
      return;
    }
    if (mode && (registering || resetting) && password !== confirm) {
      setError("两次输入的密码不一致");
      return;
    }
    busy(true);
    setError("");
    setNotice("");
    try {
      if (mode === null) {
        await reloadMode();
        return;
      }
      let user: User;
      if (!mode) {
        user = await post<User>(registering ? "/register" : "/login", {
          username: name,
          password,
        });
      } else if (purpose === "password") {
        if (!studentEmail.test(address)) throw new Error(emailHint);
        user = await post<User>("/auth/password", {
          email: email.trim(),
          password,
        });
      } else {
        const fields = {
          purpose,
          challenge_id: challenge!.id,
          code,
          ...(registering || resetting ? { password } : {}),
        };
        if (resetting) {
          await post("/auth/reset", fields);
          discard();
          setPassword("");
          setConfirm("");
          setPurpose("password");
          setPasswordLimits((old) => ({ ...old, [address]: 0 }));
          setNotice("密码已重置，请使用新密码登录。");
          return;
        }
        user = await post<User>("/auth/verify", fields);
      }
      save(scope, null);
      onSuccess(user);
    } catch (e) {
      if (
        purpose === "password" &&
        e instanceof ApiError &&
        e.retryAfter &&
        (e.status === 401 || e.status === 429)
      ) {
        const start = Date.now();
        const end = start + 1000 * e.retryAfter;
        setNow(start);
        setPasswordLimits((old) => ({ ...old, [address]: end }));
      } else setError(e instanceof Error ? e.message : "账号操作失败");
    } finally {
      busy(false);
    }
  }
  const tabs: [Purpose, string][] = mode
    ? [
        ["password", "密码登录"],
        ...(purpose === "login" ? [["login", "验证码登录"] as [Purpose,string]] : []),
        ["register", "注册"],
      ]
    : [
        ["password", "登录"],
        ["register", "注册"],
      ];
  return (
    <form
      className="login-form"
      autoComplete={testMode ? "off" : "on"}
      onSubmit={submit}
    >
      {mode === null ? (
        <p role="status">暂时无法确认登录方式。</p>
      ) : (
        <>
          {!staff &&
            (resetting ? (
              <div className="auth-help">
                <h3>找回集市密码</h3>
                <button
                  type="button"
                  className="small-link"
                  disabled={loading}
                  onClick={() => change("password")}
                >
                  返回登录
                </button>
              </div>
            ) : (
              <div
                className="region auth-switch"
                role="group"
                aria-label="账号操作"
              >
                {tabs.map(([key, label]) => (
                  <button
                    type="button"
                    key={key}
                    disabled={loading}
                    aria-label={key === "register" ? "注册账号" : label}
                    aria-pressed={purpose === key}
                    onClick={() => change(key)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            ))}
          {testMode && purpose === "password" && (
            <div className="demo-accounts">
              <p>选一个测试账号，自动填入邮箱和初始密码。</p>
              <div>
                {Array.from("ABCDE", (letter) => (
                  <button
                    key={letter}
                    type="button"
                    disabled={loading}
                    aria-pressed={
                      address ===
                      "test.stu" + letter.toLowerCase() + "@student.must.edu.mo"
                    }
                    onClick={() => {
                      discard();
                      setEmail("test.stu" + letter + "@student.must.edu.mo");
                      setPassword("Campus2026!");
                    }}
                  >
                    stu{letter}
                  </button>
                ))}
              </div>
            </div>
          )}
          {mode && (
            <div className="field">
              <div className="auth-help">
                <label htmlFor="auth-email">
                  {staff ? "管理员邮箱" : "学生邮箱"}
                </label>
                {challenge && (
                  <button
                    type="button"
                    disabled={loading}
                    className="small-link"
                    onClick={discard}
                  >
                    修改邮箱
                  </button>
                )}
              </div>
              <input
                id="auth-email"
                type="email"
                autoComplete="username"
                required
                placeholder={
                  staff
                    ? "已授权的邮箱地址"
                    : testMode
                      ? "test.stuF@student.must.edu.mo"
                      : "学号@student.must.edu.mo"
                }
                value={email}
                readOnly={!!challenge}
                disabled={loading}
                onChange={(e) => {
                  setEmail(e.target.value);
                  setError("");
                  setNotice("");
                  setNow(Date.now());
                }}
              />
              {testMode && registering && !challenge && (
                <small>
                  请用未注册的模拟邮箱，如 test.stuF@student.must.edu.mo
                </small>
              )}
            </div>
          )}
          {(!mode || registering) && (
            <label className="field">
              {mode ? "站内昵称" : "账号"}
              <input
                autoComplete={mode ? "nickname" : "username"}
                pattern="[A-Za-z0-9_\-]{1,15}"
                maxLength={15}
                placeholder="1–15 位字母、数字、下划线或短横线"
                value={name}
                readOnly={!!challenge}
                disabled={loading}
                required
                onChange={(e) => {
                  setName(e.target.value);
                  setError("");
                }}
              />
            </label>
          )}
          {needsCode && (
            <div className="field">
              <label htmlFor="auth-code">邮箱验证码</label>
              <div className="code-entry">
                <input
                  id="auth-code"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  placeholder="6 位数字"
                  value={code}
                  required
                  disabled={!challenge || loading || expired}
                  onChange={(e) => {
                    setCode(e.target.value);
                    setError("");
                  }}
                />
                <button
                  className="white-button"
                  type="button"
                  disabled={loading || remaining > 0}
                  onClick={() => void send()}
                >
                  {remaining
                    ? remaining + " 秒后重发"
                    : challenge
                      ? "重新发送"
                      : "获取验证码"}
                </button>
              </div>
              {error && <p className="form-error" role="alert">{error}</p>}
              {!error && !challenge && <small role="status">{loading ? "正在申请验证码…" :
                remaining ? "这次操作需要新的验证码。倒计时结束后再获取。" :
                "请先获取本次"+(registering?"注册":resetting?"重置密码":"登录")+"的验证码。"}</small>}
              {expired ? (
                <p className="form-error">验证码已过期，请重新发送。</p>
              ) : (
                challenge && (
                  <>
                    {testMode && challenge.demoCode && (
                      <div className="sample-code" role="status">
                        模拟收件箱 <strong>{challenge.demoCode}</strong>
                        <button
                          type="button"
                          className="small-link"
                          onClick={() => setCode(challenge.demoCode!)}
                        >
                          填入
                        </button>
                      </div>
                    )}
                    <small>
                      {!testMode && registering ? (
                        "已注册？请直接登录。新用户请查收邮件，也看看垃圾邮件。仅最新验证码有效，5 分钟内使用。"
                      ) : (
                        <>
                          {testMode ? "" : "已受理发送请求，请检查邮箱及垃圾邮件。"}请使用最近一次申请的验证码，5 分钟内有效，重发成功后旧码失效。
                          {!testMode && !staff && "未注册的邮箱请先注册。"}
                        </>
                      )}
                    </small>
                  </>
                )
              )}
            </div>
          )}
          {!mode ? (
            <label className="field">
              密码
              <input
                type="password"
                autoComplete={registering ? "new-password" : "current-password"}
                required
                minLength={registering ? 8 : 1}
                maxLength={31}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
          ) : purpose === "password" ? (
            <PasswordField
              key="login"
              label="登录密码"
              value={password}
              setValue={(v) => {
                setPassword(v);
                setError("");
              }}
              disabled={loading}
            />
          ) : (
            (registering || resetting) && (
              <>
                <PasswordField
                  key={purpose}
                  label={resetting ? "新密码" : "设置密码"}
                  creating
                  value={password}
                  setValue={(v) => {
                    setPassword(v);
                    setError("");
                  }}
                  disabled={loading}
                />
                <PasswordField
                  label="确认密码"
                  creating
                  value={confirm}
                  setValue={(v) => {
                    setConfirm(v);
                    setError("");
                  }}
                  disabled={loading}
                />
                <small>请设置独立的集市密码，勿使用学校邮箱密码。</small>
              </>
            )
          )}
          {mode && purpose === "password" && (
            <div className="auth-help">
              {locked > 0 ?
                <button type="button" className="small-link" onClick={() => change("login")}>验证码登录</button> :
                <details className="other-login">
                  <summary>其他登录方式</summary>
                  <button className="small-link" type="button" disabled={loading} onClick={() => change("login")}>验证码登录</button>
                </details>}
              <button
                className="small-link"
                type="button"
                disabled={loading}
                onClick={() => change("reset")}
              >
                忘记密码？
              </button>
            </div>
          )}
        </>
      )}
      {locked > 0 && (
        <p className="form-error" role="alert">
          密码登录暂时受限。你可以用验证码登录，或点「忘记密码？」重设密码，立即解除限制。
        </p>
      )}
      {!needsCode && error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="meta" role="status">
          {notice}
        </p>
      )}
      <button
        type="submit"
        className="white-button auth-submit"
        disabled={
          loading || locked > 0 || (needsCode && (!challenge || expired))
        }
      >
        {loading
          ? "请稍候…"
          : locked > 0
            ? waitTime(locked) + " 后可用密码登录"
            : mode === null
              ? "重新连接"
              : resetting
                ? "重置密码"
                : registering
                  ? "确认注册"
                  : "确认登录"}
      </button>
    </form>
  );
}
