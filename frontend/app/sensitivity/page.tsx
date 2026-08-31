"use client";

import { SensitivityPanel } from "@/components/panels/SensitivityPanel";
import { PageContent } from "@/components/PageContent";

export default function SensitivityPage() {
  return (
    <div className="flex flex-1 flex-col">
      <PageContent title="敏感性分析">
        <SensitivityPanel />
      </PageContent>
    </div>
  );
}
