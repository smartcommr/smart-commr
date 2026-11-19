import { ArrowLeft, ClipboardList, DoorOpen, FileBarChart, Maximize2, Megaphone, RefreshCw, Search, Settings } from "lucide-react";
import { Link } from "react-router-dom";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";

import diagramUrl from "@/assets/dacr-framework.webp";

/**
 * The DACR Framework, in the product that implements it.
 *
 * Content is transcribed from *The David Akpan's Community Mobilization,
 * Monitoring and Reporting Framework* — the document this platform digitizes. It
 * is reproduced rather than paraphrased: the three components and four phases are
 * the vocabulary the whole application is organised around (the project hub's
 * tabs, the tool codes, the sync contract), so a summary that drifted from the
 * source would quietly become a second definition of the framework.
 *
 * Static by design. This is doctrine, not data: it has no per-instance state, so
 * it needs no endpoint, no permission and no query.
 */
const COMPONENTS = [
  {
    name: "Mobilization",
    tagline: "Engage · Empower · Activate",
    icon: Megaphone,
    body:
      "Outlines a standard process and protocol for engaging, strengthening and empowering communities, their stakeholders and structures, using standard tools and approaches to enhance participation and promote ownership and sustainability.",
  },
  {
    name: "Monitoring",
    tagline: "Track · Measure · Learn",
    icon: Search,
    body: "Outlines approaches and standards focused on tracking activities, measuring performance, and learning from real-time field data.",
  },
  {
    name: "Reporting",
    tagline: "Document · Share · Improve",
    icon: FileBarChart,
    body:
      "Outlines approaches and standards that support the process, documentation, analysis, sharing, and continuous improvement of program activities and outcomes.",
  },
];

const PHASES = [
  {
    name: "Entry",
    tagline: "Introduce · Gain Access · Build Trust",
    icon: DoorOpen,
    body: "Program teams engage key community stakeholders for program buy-in, participation, ownership and support, using a set of standard tools.",
  },
  {
    name: "Planning",
    tagline: "Assess · Prioritize · Plan Together",
    icon: ClipboardList,
    body:
      "Identifying target communities, mapping households, setting mobilization targets, selecting communication channels, and preparing work plans while adhering to standard protocols and tools.",
  },
  {
    name: "Implementation",
    tagline: "Act · Facilitate · Deliver",
    icon: Settings,
    body:
      "Prevention and response activities — household visits, community meetings, sensitization sessions, demand-generation activities and other community engagement interventions — supported by real-time data collection and reporting.",
  },
  {
    name: "Transition",
    tagline: "Handover · Sustain · Scale",
    icon: RefreshCw,
    body: "Performance review, documentation of lessons learned, feedback collection, and the handover of responsibilities to local structures where appropriate.",
  },
];

const THEORY_OF_CHANGE = [
  { lead: "IF", text: "a user-friendly, acceptable SMART CoMM-R equipped with a GIS-enabled toolkit is used to plan, implement, monitor and report polio programs," },
  { lead: "AND", text: "it is used more effectively and consistently, with minimal support and accountability," },
  { lead: "THEN", text: "we will have improved (higher quality) community mobilization, increased vaccine uptake and reduced zero-dose children in Nigeria." },
];

const RESULT_LEVELS = [
  { level: "Outputs", text: "Change in the internal systems, skills and approaches for mobilization, monitoring and reporting using SMART tools." },
  { level: "Outcomes", text: "Improved effectiveness, efficiency, quality, performance and uptake of vaccines." },
  { level: "Impact", text: "Improved health and reduced zero-dose in Nigeria." },
];

export function FrameworkPage() {
  return (
    <div className="space-y-8">
      <div className="space-y-2">
        <Link to="/" className="inline-flex items-center gap-1 text-small text-interactive hover:underline">
          <ArrowLeft className="h-3.5 w-3.5" /> Home
        </Link>
        <PageHeader
          title="The DACR Framework"
          description="The David Akpan's Community Mobilization, Monitoring and Reporting Framework — the doctrine this platform digitizes."
        />
      </div>

      <figure className="space-y-3">
        {/* The diagram carries the whole framework at a glance, so its alt text has to
            say what it shows rather than name it — a screen-reader user gets the
            components, phases and values from the sections below, but not from a
            filename.

            Sized to the viewport, not to the column. It is square, so height is the
            binding constraint: on the 1366×768 laptop this product targets, anything
            wider than about 600px no longer fits on screen at once, and a diagram you
            have to scroll to assemble in your head is not "at a glance". The two caps
            are both real — `100dvh` keeps it whole on a short screen, 1254px stops it
            upscaling past the source on a tall one — and whichever bites first wins.
            The 14rem is the page furniture above it (shell header, padding, back link,
            title) measured rather than guessed: at 12rem it overflowed by 14px, which
            is exactly the kind of nearly-right that puts a scrollbar on the one page
            that must not need one.

            Full detail is a click away rather than forced on everyone, because the
            small print inside each phase genuinely needs the native size and a 768px
            screen cannot give it. */}
        <a href={diagramUrl} target="_blank" rel="noreferrer" className="block rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2">
          <img
            src={diagramUrl}
            alt="The DACR Framework: Mobilization, Monitoring and Reporting surrounding a four-phase funnel of Entry, Planning, Implementation and Transition, with the community at the centre and the values Collaboration, Accountability, Innovation and Sustainability beneath."
            className="mx-auto block h-auto w-auto max-h-[calc(100dvh-14rem)] max-w-full rounded-xl border border-border bg-white shadow-xs"
            width={1254}
            height={1254}
          />
        </a>
        <figcaption className="space-y-1 text-center">
          <span className="block text-body text-muted-foreground">
            The community sits at the centre of everything — Collaboration · Accountability · Innovation · Sustainability.
          </span>
          <a href={diagramUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-small font-medium text-interactive hover:underline">
            View full size <Maximize2 className="h-3.5 w-3.5" />
          </a>
        </figcaption>
      </figure>

      <Card>
        <CardContent className="pt-6">
          <p className="text-body text-foreground">
            A structured, organized and standard framework that provides a step-by-step interconnected guide for meaningful and sustainable community
            mobilization, monitoring and reporting of program interventions spanning health, education, food security, livelihood, peacebuilding and more.
          </p>
          <p className="mt-3 text-body text-muted-foreground">
            It serves as an operational blueprint for frontline workers, community mobilizers, supervisors, program managers, government stakeholders and
            partners, to ensure that community-focused programs are implemented in a result-oriented and sustainable manner.
          </p>
        </CardContent>
      </Card>

      <section className="space-y-3">
        <h2 className="text-h2 text-foreground">The three components</h2>
        <p className="text-body text-muted-foreground">The framework is built around three interconnected components.</p>
        <div className="grid gap-4 md:grid-cols-3">
          {COMPONENTS.map(({ name, tagline, body, icon: Icon }) => (
            <Card key={name}>
              <CardHeader className="flex-row items-center gap-3 space-y-0">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
                  <Icon className="h-4 w-4" />
                </span>
                <div>
                  <CardTitle>{name}</CardTitle>
                  <p className="text-caption text-muted-foreground">{tagline}</p>
                </div>
              </CardHeader>
              <CardContent className="pt-0 text-small text-muted-foreground">{body}</CardContent>
            </Card>
          ))}
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-h2 text-foreground">The implementation path</h2>
        <p className="text-body text-muted-foreground">
          Four phases, each enriched with a set of SMART tools that can be used independently or interconnectedly across the phases, depending on the need and
          focus of the program.
        </p>
        <ol className="space-y-3">
          {PHASES.map(({ name, tagline, body, icon: Icon }, index) => (
            <li key={name}>
              <Card>
                <CardContent className="flex gap-4 pt-6">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-muted text-muted-foreground">
                    <Icon className="h-4 w-4" />
                  </span>
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-baseline gap-2">
                      <span className="text-eyebrow uppercase tabular-nums text-muted-foreground">Phase {index + 1}</span>
                      <h3 className="text-h3 text-foreground">{name}</h3>
                      <span className="text-caption text-muted-foreground">{tagline}</span>
                    </div>
                    <p className="text-small text-muted-foreground">{body}</p>
                  </div>
                </CardContent>
              </Card>
            </li>
          ))}
        </ol>
      </section>

      <section className="space-y-3">
        <h2 className="text-h2 text-foreground">What SMART CoMM-R adds</h2>
        <Card>
          <CardContent className="pt-6 text-body text-muted-foreground">
            SMART CoMM-R integrates digital tools, GIS-enabled monitoring, standardized indicators, supervision checklists and reporting dashboards. These
            enable program managers to track field activities in real time, identify implementation gaps quickly, and make evidence-based decisions — a
            comprehensive system for mobilizing communities, monitoring field activities, reporting results, and using data for continuous improvement.
          </CardContent>
        </Card>
      </section>

      <section className="space-y-3">
        <h2 className="text-h2 text-foreground">Theory of change</h2>
        <Card>
          <CardContent className="space-y-3 pt-6">
            {THEORY_OF_CHANGE.map(({ lead, text }) => (
              <p key={lead} className="text-body text-foreground">
                <span className="mr-2 font-semibold text-interactive">{lead}</span>
                {text}
              </p>
            ))}
          </CardContent>
        </Card>
        <div className="grid gap-4 md:grid-cols-3">
          {RESULT_LEVELS.map(({ level, text }) => (
            <Card key={level}>
              <CardHeader>
                <CardTitle>{level}</CardTitle>
              </CardHeader>
              <CardContent className="pt-0 text-small text-muted-foreground">{text}</CardContent>
            </Card>
          ))}
        </div>
      </section>
    </div>
  );
}
