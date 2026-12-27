import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight } from "lucide-react";

import { messageFor } from "../../api/client";
import { warehouseApi } from "../../api/endpoints/warehouse";
import { warehouseKeys } from "../../api/queries/warehouse";
import { useToast } from "../../ui";

type Props = { kbId: number; disabled?: boolean; more?: boolean; mode?: "import" | "files" | "analysis" };

export function ConnectDirectory({ kbId, disabled, more, mode = "import" }: Props) {
  const client = useQueryClient();
  const toast = useToast();
  const [connecting, setConnecting] = useState(false);
  const requestKey = useRef<string | null>(null);
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    const handleReturn = (event: PageTransitionEvent) => {
      if (!event.persisted) return;
      setConnecting(false);
      requestKey.current = null;
      void client.invalidateQueries({ queryKey: warehouseKeys.authorizations(kbId) });
    };
    window.addEventListener("pageshow", handleReturn);
    return () => {
      mounted.current = false;
      window.removeEventListener("pageshow", handleReturn);
    };
  }, [client, kbId]);

  async function connect() {
    setConnecting(true);
    try {
      requestKey.current ??= crypto.randomUUID();
      const request = await warehouseApi.authorizations.create(
        kbId, mode === "import" ? ["asset:read"] : ["asset:read", "asset:write"], requestKey.current,
      );
      if (!mounted.current) return;
      if (mode !== "import") sessionStorage.setItem(`knowledge:warehouse-return:${request.id}`, mode);
      window.location.assign(request.authorization_url);
    } catch (cause) {
      setConnecting(false);
      toast.error(messageFor(cause, "无法打开 Warehouse，请重试"));
    }
  }

  const label = mode !== "import" ? "连接读写目录" : more ? "连接其他目录" : "连接 Warehouse 目录";
  return (
    <button type="button" className={more ? "outline-button" : "primary-button"} disabled={disabled || connecting} onClick={() => void connect()}>
      {connecting ? "正在前往 Warehouse…" : label}<ArrowUpRight size={16} aria-hidden />
    </button>
  );
}
