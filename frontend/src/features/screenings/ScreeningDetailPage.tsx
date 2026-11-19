import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Download, Smartphone } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";

import { AccessDenied, isAccessError, orThrow, retryUnlessDenied } from "@/app/denied";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { FullScreenSpinner } from "@/components/ui/spinner";
import { queryKeys } from "@/lib/query-keys";

import { downloadScreeningPdf, getScreening } from "./api";
import { useOptionLabels } from "@/features/refdata/useOptionItems";

import { SCREENING_OPTION_LISTS } from "./constants";

export function ScreeningDetailPage() {
  const { screeningId = "", projectId } = useParams();
  const [downloading, setDownloading] = useState(false);
  // Label maps, retired codes included — see ChipCard.
  const labels = useOptionLabels(SCREENING_OPTION_LISTS).data ?? {};
  const query = useQuery({ queryKey: queryKeys.screening(screeningId), queryFn: () => orThrow(getScreening(screeningId)), retry: retryUnlessDenied });

  if (query.isLoading) return <FullScreenSpinner />;
  if (isAccessError(query.error)) return <AccessDenied error={query.error} />;
  const s = query.data;
  if (!s) return <ErrorState title="Screening not found" onRetry={() => query.refetch()} />;

  const exportPdf = async () => {
    setDownloading(true);
    try {
      await downloadScreeningPdf(s.id, s.name);
    } catch {
      toast.error("Export failed");
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="space-y-2">
          {/* Back to the list you came from: the project's pool inside the hub, the
              whole register at the unlisted top-level path. */}
          <Link to={projectId ? `/projects/${projectId}/mobilization/screenings` : "/screenings"} className="inline-flex items-center gap-1 text-small text-interactive hover:underline">
            <ArrowLeft className="h-3.5 w-3.5" /> Screenings
          </Link>
          <h1 className="flex items-center gap-2 text-h1 text-foreground">
            {s.name}
            {s.from_mobile ? <Badge variant="outline"><Smartphone className="mr-1 h-3 w-3" />Mobile</Badge> : <Badge variant="default">Web</Badge>}
          </h1>
          <p className="text-small text-muted-foreground">{s.phone}{s.email ? ` · ${s.email}` : ""}</p>
        </div>
        <Button variant="secondary" onClick={exportPdf} disabled={downloading}>
          <Download className="h-4 w-4" /> {downloading ? "Preparing…" : "Export PDF"}
        </Button>
      </div>

      <Card>
        <CardHeader><CardTitle>Bio-data & location</CardTitle></CardHeader>
        <CardContent className="grid gap-5 sm:grid-cols-2">
          <Detail label="Date of birth" value={s.date_of_birth ?? "—"} />
          <Detail label="Residential address" value={s.residential_address || "—"} />
          <Detail label="State" value={s.state_name || "—"} />
          <Detail label="LGA" value={s.lga_name || "—"} />
          <Detail label="Ward" value={s.ward_name || "—"} />
          <Detail label="Settlement" value={s.settlement_name || "—"} />
          <Detail label="Discipline" value={s.discipline ? labels.disciplines?.[s.discipline] ?? s.discipline : "—"} />
          <Detail label="Years of experience" value={labels.experience_band?.[s.experience_band] ?? s.experience_band} />
        </CardContent>
      </Card>

      <ChipCard title="Qualifications" codes={s.qualifications} labels={labels.qualifications ?? {}} />
      <ChipCard title="Trainings attended" codes={s.trainings} labels={labels.trainings ?? {}} />
      <ChipCard title="Languages" codes={s.languages} labels={labels.languages_spoken ?? {}} />
      <ChipCard title="Core skills" codes={s.core_skills} labels={labels.core_skills ?? {}} />
      <ChipCard title="IT skills" codes={s.it_skills} labels={labels.it_skills ?? {}} />
      <ChipCard title="Applications" codes={s.applications} labels={labels.data_applications ?? {}} />
    </div>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-eyebrow uppercase text-muted-foreground">{label}</div>
      <div className="mt-0.5 text-body text-foreground">{value}</div>
    </div>
  );
}

/** A code list rendered as chips. Takes a label *map* rather than the choices,
 *  because it must name retired options too — a screening captured last month
 *  against an option since retired should read as words, not as a slug. */
function ChipCard({ title, codes, labels }: { title: string; codes: string[]; labels: Record<string, string> }) {
  return (
    <Card>
      <CardHeader><CardTitle>{title}</CardTitle></CardHeader>
      <CardContent>
        {codes?.length ? (
          <div className="flex flex-wrap gap-2">
            {codes.map((c) => (
              <Badge key={c} variant="outline">{labels[c] ?? c}</Badge>
            ))}
          </div>
        ) : (
          <p className="text-small text-muted-foreground">None recorded.</p>
        )}
      </CardContent>
    </Card>
  );
}
