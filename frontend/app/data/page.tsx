"use client";

import { useRouter } from "next/navigation";
import { useAppStore } from "@/store/useAppStore";
import { ScenarioList } from "@/components/scenario/ScenarioList";
import { PageContent } from "@/components/PageContent";

/**
 * 数据中枢——场景管理入口。
 */
export default function DataPage() {
  const router = useRouter();

  return (
    <div className="flex h-full flex-col">
      <PageContent title="场景列表">
        <ScenarioList
          onEdit={(id) => router.push(`/scenario?id=${id}`)}
          onCreate={() => router.push("/scenario?new=true")}
        />
      </PageContent>
    </div>
  );
}
