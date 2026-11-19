import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Boxes } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { DataTable, type Column } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { SummaryChips } from "@/components/ui/summary-chips";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { ExportMenu } from "@/features/projects/ExportMenu";
import { listResources, type ResourceItem } from "@/features/problems/api";
import { queryKeys } from "@/lib/query-keys";

const ALL = "__all__";

const COLUMNS: Column<ResourceItem>[] = [
  { key: "resource_type_name", header: "Resource", render: (r) => <span className="font-medium text-foreground">{r.resource_type_name}</span> },
  { key: "available", header: "Available", render: (r) => (r.available ? <Badge variant="outline">Yes</Badge> : <Badge variant="default">No</Badge>) },
  { key: "status", header: "Status", render: (r) => (r.status ? <Badge variant={r.status === "functional" ? "outline" : "destructive"}>{r.status === "functional" ? "Functional" : "Non-functional"}</Badge> : "—") },
  { key: "location", header: "Location", render: (r) => r.location || "—" },
  { key: "owned_managed_by", header: "Owned / managed by", render: (r) => r.owned_managed_by || "—" },
];

export function ResourcesTab() {
  const { communityId = "" } = useParams();
  const [status, setStatus] = useState<string | undefined>();
  const [available, setAvailable] = useState<string | undefined>();
  const [search, setSearch] = useState("");
  const filters = { ...(status ? { status } : {}), ...(available ? { available } : {}), ...(search ? { search } : {}) };
  const key = JSON.stringify(filters);
  const query = useQuery({ queryKey: queryKeys.resources(communityId, key), queryFn: async () => (await listResources(communityId, filters)).data ?? [], placeholderData: keepPreviousData });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap items-end gap-3">
          <SearchFilterBar className="min-w-[260px]" values={search ? { search } : {}} onChange={(patch) => setSearch(patch.search ?? "")} placeholder="Search resources…" />
          <div className="w-44">
            <Field label="Status" htmlFor="res-status">
              <Select value={status ?? ALL} onValueChange={(v) => setStatus(v === ALL ? undefined : v)}>
                <SelectTrigger id="res-status"><SelectValue placeholder="Any" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value={ALL}>Any status</SelectItem>
                  <SelectItem value="functional">Functional</SelectItem>
                  <SelectItem value="non_functional">Non-functional</SelectItem>
                </SelectContent>
              </Select>
            </Field>
          </div>
          <div className="w-44">
            <Field label="Availability" htmlFor="res-avail">
              <Select value={available ?? ALL} onValueChange={(v) => setAvailable(v === ALL ? undefined : v)}>
                <SelectTrigger id="res-avail"><SelectValue placeholder="Any" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value={ALL}>Any</SelectItem>
                  <SelectItem value="true">Available</SelectItem>
                  <SelectItem value="false">Not available</SelectItem>
                </SelectContent>
              </Select>
            </Field>
          </div>
        </div>
        <ExportMenu resource="resources" filters={{ community: communityId }} />
      </div>

      {!query.isLoading && (query.data?.length ?? 0) > 0 ? (
        <SummaryChips
          chips={[
            { label: "Functional", value: (query.data ?? []).filter((r) => r.status === "functional").length, variant: "success" },
            { label: "Non-functional", value: (query.data ?? []).filter((r) => r.status === "non_functional").length, variant: "destructive" },
            { label: "Available", value: (query.data ?? []).filter((r) => r.available).length },
          ]}
        />
      ) : null}

      <DataTable
        columns={COLUMNS}
        rows={query.data ?? []}
        loading={query.isLoading}
        error={query.isError ? "We couldn't load resources." : null}
        onRetry={() => query.refetch()}
        emptyState={<EmptyState icon={Boxes} title="No resources mapped" description="Approve a mobile-captured Community Resource Mapping in the review queue to see it here." />}
      />
    </div>
  );
}
