"use client";

import { use, useEffect } from "react";
import { useRouter } from "next/navigation";
import { Loader2 } from "lucide-react";

/** Redirect /jobs/[id] seamlessly into the unified vFlat Page Containers view (/studio/[id]) */
export default function JobRedirectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();

  useEffect(() => {
    router.replace(`/studio/${id}`);
  }, [id, router]);

  return (
    <div className="flex h-screen items-center justify-center bg-white">
      <Loader2 className="h-8 w-8 animate-spin text-[#23c2a2]" />
    </div>
  );
}
