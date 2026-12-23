import { useState } from "react";
import { request } from "@/lib/api";

export default function PdfButton({ path }: { path: string }) {
  const [failed, setFailed] = useState(false);
  return <button className="text-sm text-accentDark font-medium hover:underline" onClick={async (event) => {
    event.stopPropagation();
    setFailed(false);
    try {
      const file = await (await request(path)).blob();
      const link = document.createElement("a");
      link.href = URL.createObjectURL(file);
      link.download = path.split("/").slice(1, 3).join("-") + ".pdf";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    } catch {
      setFailed(true);
    }
  }}>{failed ? "Download failed. Retry" : "↓ Download PDF"}</button>;
}
