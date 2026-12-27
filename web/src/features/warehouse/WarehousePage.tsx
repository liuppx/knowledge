import { useNavigate } from "react-router-dom";

import { BindingsPanel } from "../assets/BindingsPanel";
import { DirectoryTarget } from "./DirectoryTarget";

export function WarehousePage() {
  const navigate = useNavigate();
  return (
    <div className="warehouse-page">
      <header className="page-header"><h1>从 Warehouse 导入</h1></header>
      <DirectoryTarget>{(kbId) => (
        <BindingsPanel key={kbId} kbId={kbId}
          onTaskCreated={(taskId) => navigate(`/knowledge/${kbId}/assets?task=${taskId}`)} />
      )}</DirectoryTarget>
    </div>
  );
}
