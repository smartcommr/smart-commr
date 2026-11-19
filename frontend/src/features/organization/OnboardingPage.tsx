import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { FullScreenSpinner } from "@/components/ui/spinner";
import { queryKeys } from "@/lib/query-keys";

import { getProfile, patchProfile } from "./api";
import { ComplianceChecklist } from "./ComplianceChecklist";

const schema = z.object({ org_name: z.string().min(1, "Enter your organization name.") });
type FormValues = z.infer<typeof schema>;

export function OnboardingPage() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const profileQuery = useQuery({ queryKey: queryKeys.orgProfile, queryFn: async () => (await getProfile()).data });

  const saveName = useMutation({
    mutationFn: (values: FormValues) => patchProfile({ org_name: values.org_name }),
    onSuccess: (res) => {
      if (res.status) {
        queryClient.invalidateQueries({ queryKey: queryKeys.orgProfile });
        queryClient.invalidateQueries({ queryKey: queryKeys.onboardingStatus });
        toast.success("Organization name saved");
      } else {
        toast.error(res.message);
      }
    },
  });

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ resolver: zodResolver(schema), values: { org_name: profileQuery.data?.org_name ?? "" } });

  if (profileQuery.isLoading) return <FullScreenSpinner />;
  const profile = profileQuery.data;
  const named = !!profile?.org_name;

  return (
    <div className="mx-auto max-w-2xl space-y-6 p-6">
      <div className="space-y-1">
        <h1 className="text-display text-foreground">Set up your organization</h1>
        <p className="text-small text-muted-foreground">
          Enter your organization name to get started. You can supply the remaining Government Recognition details now or any time later.
        </p>
      </div>

      <Card>
        <CardContent className="pt-6">
          <form className="flex flex-col gap-3 sm:flex-row sm:items-end" onSubmit={handleSubmit((v) => saveName.mutateAsync(v))} noValidate>
            <div className="flex-1">
              <Field label="Organization name" htmlFor="org-name" error={errors.org_name?.message}>
                <Input id="org-name" placeholder="e.g. eHealth Africa" {...register("org_name")} />
              </Field>
            </div>
            <Button type="submit" disabled={isSubmitting}>
              Save
            </Button>
          </form>
        </CardContent>
      </Card>

      {named && profile ? (
        <>
          <Card>
            <CardHeader>
              <CardTitle>Government Recognition compliance</CardTitle>
            </CardHeader>
            <CardContent>
              <ComplianceChecklist profile={profile} />
            </CardContent>
          </Card>
          <div className="flex justify-end">
            <Button onClick={() => navigate("/")}>
              Continue to dashboard <ArrowRight className="h-4 w-4" />
            </Button>
          </div>
        </>
      ) : (
        <p className="text-small text-muted-foreground">Save your organization name to unlock the compliance checklist and the rest of the platform.</p>
      )}
    </div>
  );
}
