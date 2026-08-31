"use client";

import { ComparePanel } from "@/components/panels/ComparePanel";
import { PageContent } from "@/components/PageContent";

export default function ComparePage() {
  return (
    <div className="flex flex-1 flex-col">
      <PageContent title="多路线对比">
        <ComparePanel />
      </PageContent>
    </div>
  );
}
