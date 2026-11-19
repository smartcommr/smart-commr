import { useMutation, useQueryClient } from "@tanstack/react-query";
import { MessageSquare, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Field } from "@/components/ui/field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { queryKeys } from "@/lib/query-keys";

import { addReportComment, deleteReportComment, type ReportDetail } from "./api";

const WHOLE = "__whole__";

/**
 * The thread on a report (W-REP-009): discussion, not mutation. A comment may be
 * about the whole report or anchored to one section; only its author may remove it,
 * and removal keeps the audit body. Comments arrive with the report detail, so this
 * panel has no list query of its own.
 */
export function CommentsPanel({ report, focusSection, onFocusSection }: { report: ReportDetail; focusSection?: string | null; onFocusSection?: (key: string | null) => void }) {
  const queryClient = useQueryClient();
  const [body, setBody] = useState("");
  const [section, setSection] = useState<string>(focusSection ?? WHOLE);
  useEffect(() => {
    if (focusSection !== undefined) setSection(focusSection ?? WHOLE);
  }, [focusSection]);

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.report(report.id) });
    queryClient.invalidateQueries({ queryKey: queryKeys.fieldReportsAll });
  };

  const post = useMutation({
    mutationFn: () => addReportComment(report.template, report.id, { body: body.trim(), section_key: section === WHOLE ? null : section }),
    onSuccess: (res) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      toast.success("Comment added");
      setBody("");
      invalidate();
    },
  });
  const remove = useMutation({
    mutationFn: (commentId: string) => deleteReportComment(report.template, report.id, commentId),
    onSuccess: (res) => (res.status ? (toast.success("Comment removed"), invalidate()) : toast.error(res.message)),
  });

  const labels = Object.fromEntries(report.sections.map((s) => [s.key, s.label]));
  const comments = report.comments ?? [];

  return (
    <Card>
      <CardContent className="space-y-4 pt-4">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-1.5 text-h3 text-foreground">
            <MessageSquare className="h-4 w-4" /> Comments
          </h2>
          <span className="text-caption text-muted-foreground">{comments.length}</span>
        </div>

        {comments.length ? (
          <ul className="space-y-3">
            {comments.map((c) => (
              <li key={c.id} className="rounded-md border border-border bg-muted/30 px-3 py-2 text-small">
                <div className="flex items-start justify-between gap-2">
                  <div className="space-y-0.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-medium text-foreground">{c.author?.name || c.author?.email || "Unknown"}</span>
                      <span className="text-caption text-muted-foreground">{new Date(c.created_at).toLocaleString()}</span>
                      {c.section_key ? (
                        <button type="button" className="inline-flex" onClick={() => onFocusSection?.(c.section_key)}>
                          <Badge variant="outline">{labels[c.section_key] ?? c.section_key}</Badge>
                        </button>
                      ) : (
                        <Badge variant="outline">Whole report</Badge>
                      )}
                    </div>
                    <p className="whitespace-pre-wrap text-foreground">{c.body}</p>
                  </div>
                  {c.can_delete ? (
                    <Button size="sm" variant="ghost" aria-label="Delete comment" onClick={() => remove.mutate(c.id)} disabled={remove.isPending}>
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-small text-muted-foreground">No comments yet. A comment never changes the report — it is where a reviewer says what they saw.</p>
        )}

        {report.permissions.can_comment ? (
          <div className="space-y-2 border-t border-border pt-3">
            <Field label="Attach to" htmlFor="comment-section">
              <Select value={section} onValueChange={setSection}>
                <SelectTrigger id="comment-section">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={WHOLE}>Whole report</SelectItem>
                  {report.sections.map((s) => (
                    <SelectItem key={s.key} value={s.key}>
                      {s.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field label="Comment" htmlFor="comment-body">
              <Textarea id="comment-body" rows={3} value={body} onChange={(e) => setBody(e.target.value)} placeholder="What should the author or the approver know?" />
            </Field>
            <Button size="sm" onClick={() => post.mutate()} disabled={!body.trim() || post.isPending}>
              {post.isPending ? "Posting…" : "Post comment"}
            </Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
