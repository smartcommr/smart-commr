import { useState } from "react";

import { PageHeader } from "@/components/ui/page-header";
import { Tabs } from "@/components/ui/tabs";

import { GeographyTab } from "./GeographyTab";
import { OptionListsTab } from "./OptionListsTab";
import { RegistriesTab } from "./RegistriesTab";

const TABS = [
  { key: "options", label: "Option Lists" },
  { key: "geography", label: "Geography" },
  { key: "registries", label: "Registries" },
];

export function ReferenceDataPage() {
  const [active, setActive] = useState("options");
  return (
    <div className="space-y-6">
      <PageHeader title="Reference data" description="Vocabularies and registries that populate dropdowns across the platform." />
      <Tabs tabs={TABS} active={active} onChange={setActive} />
      {active === "options" ? <OptionListsTab /> : null}
      {active === "geography" ? <GeographyTab /> : null}
      {active === "registries" ? <RegistriesTab /> : null}
    </div>
  );
}
