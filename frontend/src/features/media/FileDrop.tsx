import { useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";

import { uploadFile, type MediaKind, type UploadedMedia } from "./upload";

const formatMB = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(1)} MB`;

export function FileDrop({
  kind,
  accept,
  label = "Upload file",
  maxBytes,
  multiple = false,
  onUploaded,
}: {
  kind: MediaKind;
  accept?: string;
  label?: string;
  /**
   * Reject anything larger before a byte leaves the browser. Some consumers cap
   * their file tighter than the platform's own upload limit — the organization
   * logo at 2 MB, for instance — and that cap used to be enforced only when the
   * media was *attached*, one request after the upload. The user got "Uploaded"
   * followed by a rejection, and an orphaned object in the bucket, for the entirely
   * ordinary act of picking a photo straight off a phone.
   */
  maxBytes?: number;
  /**
   * Accept several files at once, uploaded **in the order they were picked** and
   * reported one at a time (phase 41). A paper attendance or payment sheet runs to
   * continuation pages — the real Dambam bundle is sixteen — and picking them one at a
   * time, in order, sixteen times is not a thing to ask of anybody.
   *
   * Sequential rather than parallel on purpose: order is what page numbering is built
   * from, and sixteen concurrent multipart uploads from a field laptop is how the
   * fourth one fails.
   */
  multiple?: boolean;
  onUploaded: (media: UploadedMedia) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);

  const handle = async (files: File[]) => {
    const tooBig = maxBytes ? files.find((file) => file.size > maxBytes) : undefined;
    if (tooBig && maxBytes) {
      toast.error(`That file is ${formatMB(tooBig.size)} — the limit is ${formatMB(maxBytes)}.`);
      return;
    }
    setBusy(true);
    let uploaded = 0;
    for (const file of files) {
      const res = await uploadFile(file, kind);
      if (res.media) {
        onUploaded(res.media);
        uploaded += 1;
      } else {
        // Named, because on a bundle "one of them failed" is not actionable.
        toast.error(`${file.name}: ${res.error || "upload failed"}`);
      }
    }
    setBusy(false);
    if (uploaded) toast.success(uploaded === 1 ? "Uploaded" : `${uploaded} files uploaded`);
  };

  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        multiple={multiple}
        className="hidden"
        onChange={(e) => {
          const files = [...(e.target.files ?? [])];
          if (files.length) void handle(multiple ? files : files.slice(0, 1));
          e.target.value = "";
        }}
      />
      <Button variant="secondary" size="sm" onClick={() => inputRef.current?.click()} disabled={busy}>
        {busy ? <Spinner /> : label}
      </Button>
    </>
  );
}
