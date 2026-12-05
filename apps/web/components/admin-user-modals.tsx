"use client";

import { useState } from "react";

import {
  adminDeleteUser,
  adminResetUserPassword,
  type AdminUser,
} from "@/lib/auth";

const PASSWORD_CHARSET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%";

function generateStrongPassword(length = 12): string {
  const bytes = new Uint8Array(length);
  window.crypto.getRandomValues(bytes);
  return Array.from(bytes, (byte) => PASSWORD_CHARSET[byte % PASSWORD_CHARSET.length]).join("");
}

export function AdminResetPasswordModal({
  user,
  onClose,
  onSuccess,
}: {
  user: AdminUser;
  onClose: () => void;
  onSuccess: (result: { user_id: number; email: string; reset: boolean }) => void;
}) {
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function onGenerate() {
    const generated = generateStrongPassword(12);
    setPassword(generated);
    setConfirm(generated);
    setShowPassword(true);
    setCopied(false);
    setError(null);
  }

  async function onCopy() {
    if (!password) return;
    try {
      await navigator.clipboard.writeText(password);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setError("复制失败，请手动选中密码复制");
    }
  }

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (password.length < 8) {
      setError("密码至少需要 8 位");
      return;
    }
    if (password.length > 128) {
      setError("密码长度不能超过 128 位");
      return;
    }
    if (!password.trim()) {
      setError("密码不能为空白字符");
      return;
    }
    if (password !== confirm) {
      setError("两次输入的密码不一致");
      return;
    }
    setBusy(true);
    try {
      const result = await adminResetUserPassword(user.id, password);
      onSuccess(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "重置密码失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4">
      <div className="w-full max-w-sm rounded-sm bg-surface p-6 shadow-lg">
        <h2 className="font-serif text-xl text-ink">重置用户密码</h2>
        <p className="mt-1 break-all text-xs text-muted">
          {user.email ?? user.phone ?? `用户 #${user.id}`} · #{user.id}
        </p>
        <p className="mt-2 text-xs leading-5 text-muted">
          密码长度 8–128 位。重置后旧密码及该用户所有设备的登录状态将立即失效。
        </p>

        <form onSubmit={onSubmit} className="mt-4 space-y-3">
          <div>
            <div className="flex items-center justify-between">
              <label htmlFor="admin-reset-pw" className="text-xs text-muted">
                新密码
              </label>
              <div className="flex items-center gap-2 text-xs">
                <button
                  type="button"
                  onClick={onGenerate}
                  className="text-jade-deep hover:underline"
                >
                  随机生成
                </button>
                {password ? (
                  <button
                    type="button"
                    onClick={onCopy}
                    className="text-ink-soft hover:underline"
                  >
                    {copied ? "已复制" : "复制"}
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  className="text-muted hover:text-ink"
                >
                  {showPassword ? "隐藏" : "显示"}
                </button>
              </div>
            </div>
            <input
              id="admin-reset-pw"
              type={showPassword ? "text" : "password"}
              autoComplete="new-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="请输入至少 8 位新密码"
              className="mt-1 w-full rounded-sm border border-line bg-surface px-3 py-2 font-mono text-sm text-ink"
            />
          </div>

          <div>
            <label htmlFor="admin-reset-pw-confirm" className="text-xs text-muted">
              确认新密码
            </label>
            <input
              id="admin-reset-pw-confirm"
              type={showPassword ? "text" : "password"}
              autoComplete="new-password"
              value={confirm}
              onChange={(event) => setConfirm(event.target.value)}
              placeholder="请再次输入新密码"
              className="mt-1 w-full rounded-sm border border-line bg-surface px-3 py-2 font-mono text-sm text-ink"
            />
          </div>

          {error ? <p className="text-xs text-loss">{error}</p> : null}

          <div className="mt-5 flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              disabled={busy}
              className="rounded-sm border border-line px-3 py-1.5 text-xs text-ink-soft disabled:opacity-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={busy}
              className="rounded-sm bg-ink px-3 py-1.5 text-xs text-paper hover:bg-jade-deep disabled:opacity-50"
            >
              {busy ? "重置中…" : "确认重置"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export function AdminDeleteUserModal({
  user,
  onClose,
  onSuccess,
}: {
  user: AdminUser;
  onClose: () => void;
  onSuccess: (result: { user_id: number; deleted: boolean }) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onConfirm() {
    setBusy(true);
    setError(null);
    try {
      const result = await adminDeleteUser(user.id);
      onSuccess(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "移除用户失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4">
      <div className="w-full max-w-sm rounded-sm bg-surface p-6 shadow-lg">
        <h2 className="font-serif text-xl text-ink">移除用户</h2>
        <p className="mt-1 break-all text-xs text-muted">
          {user.email ?? user.phone ?? `用户 #${user.id}`} · #{user.id}
        </p>
        <div className="mt-4 rounded-sm border border-loss/30 bg-loss-soft p-3 text-xs leading-5 text-loss">
          此操作不可撤销。移除后将永久删除该用户账号及自选、消息提醒、持仓台账与登录会话；历史订单与兑换码记录将脱离账号绑定后保留用于审计。
        </div>
        {error ? <p className="mt-3 text-xs text-loss">{error}</p> : null}
        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="rounded-sm border border-line px-3 py-1.5 text-xs text-ink-soft disabled:opacity-50"
          >
            取消
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={busy}
            className="rounded-sm bg-loss px-3 py-1.5 text-xs text-paper hover:opacity-90 disabled:opacity-50"
          >
            {busy ? "移除中…" : "确认移除"}
          </button>
        </div>
      </div>
    </div>
  );
}
