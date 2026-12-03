import React, { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CheckCircle2, XCircle, Loader2, ArrowRight } from "lucide-react";
import { authService } from "@/services";
import { Button } from "@/components/ui/Button";
import { ROUTES } from "@/constants";

export const VerifyEmailPage = () => {
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const attemptedTokenRef = useRef(null);
  const [status, setStatus] = useState(token ? "loading" : "idle");
  const [message, setMessage] = useState(
    token
      ? "Verifying your email address..."
      : "Enter your email address and the 6-digit verification code from your inbox.",
  );
  const [emailInput, setEmailInput] = useState("");
  const [codeInput, setCodeInput] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!token || attemptedTokenRef.current === token) return;
    attemptedTokenRef.current = token;
    authService
      .verifyEmail(token)
      .then((res) => {
        setStatus("success");
        setMessage(res?.message || "Email verified successfully. You can now sign in.");
      })
      .catch((err) => {
        setStatus("error");
        setMessage(err?.message || "Invalid, expired, or already used verification link.");
      });
  }, [token]);

  const handleManualVerify = async (e) => {
    e.preventDefault();
    if (!emailInput.trim() || !codeInput.trim() || submitting) return;
    setSubmitting(true);
    try {
      const res = await authService.verifyEmail({ email: emailInput, code: codeInput });
      setStatus("success");
      setMessage(res?.message || "Email verified successfully. You can now sign in.");
    } catch (err) {
      setStatus("error");
      setMessage(err?.message || "Invalid or expired verification code.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50 dark:bg-slate-950 p-4">
      <div className="card max-w-md w-full p-8 text-center space-y-4">
        {status === "loading" && <Loader2 className="h-12 w-12 animate-spin text-primary-500 mx-auto" />}
        {status === "success" && <CheckCircle2 className="h-12 w-12 text-accent-500 mx-auto" />}
        {status === "error" && <XCircle className="h-12 w-12 text-danger-500 mx-auto" />}
        <h1 className="text-xl font-bold text-slate-900 dark:text-white">
          {status === "loading"
            ? "Verifying Email"
            : status === "success"
              ? "Email Verified"
              : status === "error"
                ? "Verification Failed"
                : "Verify Your Email"}
        </h1>
        <p className="text-sm text-slate-600 dark:text-slate-400">{message}</p>

        {status !== "success" && status !== "loading" && (
          <form onSubmit={handleManualVerify} className="space-y-3 text-left pt-2">
            <input
              type="email"
              required
              placeholder="you@example.com"
              value={emailInput}
              onChange={(e) => setEmailInput(e.target.value)}
              className="input-base w-full"
            />
            <input
              type="text"
              required
              maxLength={6}
              placeholder="6-digit verification code"
              value={codeInput}
              onChange={(e) => setCodeInput(e.target.value.replace(/\D/g, ""))}
              className="input-base w-full tracking-widest text-center font-mono"
            />
            <Button type="submit" fullWidth disabled={submitting}>
              {submitting ? "Verifying..." : "Verify Code"}
            </Button>
          </form>
        )}

        <Link to={ROUTES.login} className="inline-block w-full">
          <Button variant={status === "success" ? "primary" : "outline"} fullWidth>
            Continue to Login <ArrowRight className="h-4 w-4 ml-1" />
          </Button>
        </Link>
      </div>
    </div>
  );
};

export default VerifyEmailPage;
