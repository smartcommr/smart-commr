import { cva, type VariantProps } from "class-variance-authority";
import type { HTMLAttributes } from "react";

import { cn } from "@/lib/utils";

export const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-caption font-medium capitalize",
  {
    variants: {
      variant: {
        default: "bg-primary/10 text-primary dark:bg-primary/20",
        success: "bg-success/12 text-success dark:bg-success/20",
        warning: "bg-warning/15 text-warning dark:bg-warning/20",
        destructive: "bg-destructive/12 text-destructive dark:bg-destructive/20",
        outline: "border border-border text-muted-foreground",
        gold: "bg-highlight/15 text-warning dark:bg-highlight/20 dark:text-highlight",
      },
    },
    defaultVariants: { variant: "default" },
  },
);

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement>, VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
