import { useEffect, useState, type FormEvent } from "react";
import { Eye, EyeOff } from "lucide-react";
import { api, post } from "./api";

export function PasswordField({
  label,
  value,
  setValue,
  creating = false,
  disabled = false,
}: {
  label: string;
  value: string;
  setValue: (s: string) => void;
  creating?: boolean;
  disabled?: boolean;
}) {
  const [visible, setVisible] = useState(false);
  return (
    <div className="field">
      <label htmlFor={"pass-" + label}>{label}</label>
      <div className="pass-input">
        <input
          id={"pass-" + label}
          autoComplete={creating ? "new-password" : "current-password"}
          type={visible ? "text" : "password"}
          required
          disabled={disabled}
          minLength={creating ? 8 : 1}
          maxLength={128}
          placeholder={creating ? "8–128 个字符" : "请输入集市密码"}
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <button
          type="button"
          aria-label={(visible ? "隐藏" : "显示") + label}
          onClick={() => setVisible(!visible)}
        >
          {visible ? <EyeOff size={17} /> : <Eye size={17} />}
        </button>
      </div>
    </div>
  );
}

export function PasswordSettings() {
  const [has, setHas] = useState<boolean | null>(null);
  const [editing, setEditing] = useState(false);
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api<{ has_password: boolean }>("/auth/password", {
      signal: controller.signal,
    })
      .then((value) => setHas(value.has_password))
      .catch(() => {
        if (!controller.signal.aborted)
          setError("暂时无法读取密码设置，请重新打开账号页。");
      });
    return () => controller.abort();
  }, []);
  function close() {
    setPassword("");
    setCurrent("");
    setConfirm("");
    setEditing(false);
    setError("");
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (loading) return;
    if (password !== confirm) {
      setError("两次输入的密码不一致");
      return;
    }
    setLoading(true);
    setError("");
    try {
      await post("/auth/change-password", {
        password,
        ...(has ? { current_password: current } : {}),
      });
      setHas(true);
      close();
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "保存失败");
    } finally {
      setLoading(false);
    }
  }
  return (
    <section className="password-settings">
      {has === false && (
        <p className="meta">你还没有集市密码。设置后可以用邮箱和密码登录。</p>
      )}
      {has !== null && !editing && (
        <button
          className="white-button"
          type="button"
          onClick={() => {
            setSaved(false);
            setEditing(true);
          }}
        >
          {has ? "修改密码" : "设置密码"}
        </button>
      )}
      {editing && (
        <form onSubmit={submit}>
          {has && (
            <PasswordField
              label="当前密码"
              value={current}
              setValue={setCurrent}
              disabled={loading}
            />
          )}
          <PasswordField
            label="新密码"
            value={password}
            setValue={setPassword}
            creating
            disabled={loading}
          />
          <PasswordField
            label="确认密码"
            value={confirm}
            setValue={setConfirm}
            creating
            disabled={loading}
          />
          <div className="bar">
            <button type="button" disabled={loading} onClick={close}>
              取消
            </button>
            <button className="white-button" disabled={loading}>
              {loading ? "保存中…" : "保存密码"}
            </button>
          </div>
        </form>
      )}
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {saved && (
        <p role="status" className="meta">
          密码已更新
        </p>
      )}
    </section>
  );
}

type Profile = { username: string; remaining: number };
export function NicknameSettings({name, onChange}:{name:string;onChange:(name:string)=>void}) {
  const [editing,setEditing]=useState(false);
  const [value,setValue]=useState(name);
  const [left,setLeft]=useState<number|null>(null);
  const [busy,setBusy]=useState(false);
  const [message,setMessage]=useState("");
  async function update(e: FormEvent) {
    e.preventDefault();
    if (busy || !editing) return;
    setBusy(true);
    try {
      const profile=await post<Profile>("/profile",{username:value.trim()});
      setLeft(profile.remaining); onChange(profile.username);
      setEditing(false);setMessage("本月还可修改 "+profile.remaining+" 次");
    } catch(error) { setMessage(error instanceof Error ? error.message : "修改未保存，请重试"); }
    finally {setBusy(false);}
  }
  function start() {
    setValue(name);setMessage("");setEditing(true);
    void api<Profile>("/profile").then(p=>setLeft(p.remaining)).catch(()=>setLeft(null));
  }
  return <section className="nickname-settings">
    <div className="bar"><span>站内昵称　<strong>{name}</strong></span>
      {!editing && <button className="small-link" onClick={start}>修改昵称</button>}
    </div>
    {editing && <form onSubmit={update}>
      <label className="field">新昵称
        <input required value={value} maxLength={15} autoComplete="nickname" disabled={busy}
          pattern="[A-Za-z0-9_\-]{1,15}" onChange={e=>{setValue(e.target.value);setMessage("");}}/>
      </label>
      <small>1–15 位字母、数字、下划线或短横线。每月可改 3 次{left===null?"":"，本月剩 "+left+" 次"}。</small>
      <div className="actions"><button className="white-button" disabled={busy || left===0 || value.toLowerCase()===name.toLowerCase()}>保存昵称</button>
        <button type="button" className="small-link" disabled={busy} onClick={()=>{setEditing(false);setMessage("");}}>取消</button>
      </div>
    </form>}
    {message && <p role="status">{message}</p>}
  </section>
}
