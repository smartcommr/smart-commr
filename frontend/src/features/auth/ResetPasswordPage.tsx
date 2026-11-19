import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";

import { AuthLayout } from "./AuthLayout";
import { passwordResetConfirm, passwordResetRequest } from "./api";

const requestSchema = z.object({ email: z.string().email("Enter a valid email address.") });
const confirmSchema = z
  .object({
    new_password: z.string().min(8, "Use at least 8 characters."),
    confirm_password: z.string(),
  })
  .refine((v) => v.new_password === v.confirm_password, { path: ["confirm_password"], message: "Passwords do not match." });

type RequestValues = z.infer<typeof requestSchema>;
type ConfirmValues = z.infer<typeof confirmSchema>;

const backToSignIn = (
  <Link to="/login" className="text-interactive hover:underline">
    Back to sign in
  </Link>
);

function RequestForm() {
  const [done, setDone] = useState(false);
  const [message, setMessage] = useState("");
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<RequestValues>({ resolver: zodResolver(requestSchema) });

  const onSubmit = async (values: RequestValues) => {
    const res = await passwordResetRequest(values.email);
    setMessage(res.message);
    setDone(true);
  };

  if (done) {
    return (
      <AuthLayout title="Check your email" footer={backToSignIn}>
        <p className="mt-4 text-small text-muted-foreground">{message}</p>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout title="Reset password" subtitle="We'll email you a secure reset link." footer={backToSignIn}>
      <form className="mt-6 space-y-4" onSubmit={handleSubmit(onSubmit)} noValidate>
        <Field label="Email" htmlFor="email" error={errors.email?.message}>
          <Input id="email" type="email" autoComplete="email" aria-invalid={!!errors.email} {...register("email")} />
        </Field>
        <Button type="submit" className="w-full" disabled={isSubmitting}>
          {isSubmitting ? <Spinner /> : "Send reset link"}
        </Button>
      </form>
    </AuthLayout>
  );
}

function ConfirmForm({ uid, token }: { uid: string; token: string }) {
  const navigate = useNavigate();
  const [formError, setFormError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<ConfirmValues>({ resolver: zodResolver(confirmSchema) });

  const onSubmit = async (values: ConfirmValues) => {
    setFormError(null);
    const res = await passwordResetConfirm(uid, token, values.new_password);
    if (res.status) {
      navigate("/login", { replace: true });
    } else {
      setFormError(res.message || "Unable to reset password.");
    }
  };

  return (
    <AuthLayout title="Choose a new password" subtitle="Pick a strong password you don't use elsewhere.">
      <form className="mt-6 space-y-4" onSubmit={handleSubmit(onSubmit)} noValidate>
        <Field label="New password" htmlFor="new_password" error={errors.new_password?.message}>
          <Input id="new_password" type="password" autoComplete="new-password" aria-invalid={!!errors.new_password} {...register("new_password")} />
        </Field>
        <Field label="Confirm password" htmlFor="confirm_password" error={errors.confirm_password?.message}>
          <Input id="confirm_password" type="password" autoComplete="new-password" aria-invalid={!!errors.confirm_password} {...register("confirm_password")} />
        </Field>
        {formError ? <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">{formError}</p> : null}
        <Button type="submit" className="w-full" disabled={isSubmitting}>
          {isSubmitting ? <Spinner /> : "Update password"}
        </Button>
      </form>
    </AuthLayout>
  );
}

export function ResetPasswordPage() {
  const [params] = useSearchParams();
  const uid = params.get("uid");
  const token = params.get("token");

  if (uid && token) return <ConfirmForm uid={uid} token={token} />;
  return <RequestForm />;
}
