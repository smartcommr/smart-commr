import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";

import { useT } from "@/lib/i18n";

import { AuthLayout } from "./AuthLayout";
import { useAuth } from "./context";

// Validation messages are resolved through `t()` at render, so the schema carries
// keys rather than English prose (W-NFR-005).
const schema = z.object({
  email: z.string().email("auth.invalidEmail"),
  password: z.string().min(1, "auth.passwordRequired"),
});

type FormValues = z.infer<typeof schema>;

export function LoginPage() {
  const { status, login } = useAuth();
  const t = useT();
  const navigate = useNavigate();
  const location = useLocation();
  const [formError, setFormError] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ resolver: zodResolver(schema) });

  if (status === "authed") {
    const from = (location.state as { from?: string } | null)?.from ?? "/";
    return <Navigate to={from} replace />;
  }

  const onSubmit = async (values: FormValues) => {
    setFormError(null);
    const res = await login(values.email, values.password);
    if (res.status) {
      const from = (location.state as { from?: string } | null)?.from ?? "/";
      navigate(from, { replace: true });
    } else {
      setFormError(res.message || t("auth.signInFailed"));
    }
  };

  return (
    <AuthLayout
      title={t("auth.signIn")}
      subtitle={t("auth.subtitle")}
      footer={
        <Link to="/reset-password" className="text-interactive hover:underline">
          {t("auth.forgotPassword")}
        </Link>
      }
    >
      <form className="mt-6 space-y-4" onSubmit={handleSubmit(onSubmit)} noValidate>
        <Field label={t("auth.email")} htmlFor="email" error={errors.email?.message ? t(errors.email.message) : undefined}>
          <Input id="email" type="email" autoComplete="email" aria-invalid={!!errors.email} {...register("email")} />
        </Field>
        <Field label={t("auth.password")} htmlFor="password" error={errors.password?.message ? t(errors.password.message) : undefined}>
          <Input id="password" type="password" autoComplete="current-password" aria-invalid={!!errors.password} {...register("password")} />
        </Field>

        {formError ? <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">{formError}</p> : null}

        <Button type="submit" className="w-full" disabled={isSubmitting}>
          {isSubmitting ? <Spinner /> : t("auth.signIn")}
        </Button>
      </form>
    </AuthLayout>
  );
}
