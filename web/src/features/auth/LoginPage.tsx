import { useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";

import { PassportLoginPage } from "./PassportLoginPage";

export function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const from = (location.state as { from?: string } | null)?.from;
  return <PassportLoginPage onAuthenticated={() => {
    queryClient.clear();
    navigate(from && from !== "/login" ? from : "/", { replace: true });
  }} />;
}
