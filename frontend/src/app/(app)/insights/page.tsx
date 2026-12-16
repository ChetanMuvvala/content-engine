import { BarChart3 } from "lucide-react";
import { ModulePlaceholder } from "@/components/module-placeholder";
import { MODULES } from "@/lib/modules";

export const metadata = { title: "Insights" };

export default function InsightsPage() {
  return <ModulePlaceholder icon={BarChart3} module={MODULES.insights} />;
}
