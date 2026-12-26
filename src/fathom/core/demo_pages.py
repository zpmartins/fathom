"""The demo vault's pages (``fathom demo``): Brightwater Labs' people,
orgs, initiatives, platforms, meetings and sources, each dated relative to
today, in the batches the backdated git history commits them in. Split out
of ``core/demo.py`` (C1), which writes them.
"""

from __future__ import annotations

from datetime import date, timedelta


def _pages(today: date) -> list[tuple[int, str, dict[str, str]]]:
    """``(days ago, commit message, {path: text})`` batches, oldest first."""

    def d(n: int) -> str:
        return (today + timedelta(days=n)).isoformat()

    people = {
        "wiki/people/alex-moreno.md": f"""---
type: person
title: Alex Moreno
role: Head of Platform Engineering
org: "[[brightwater-labs]]"
reports_to: "[[Marta Oliveira]]"
tags: [me]
created: {d(-56)}
updated: {d(-56)}
---
# Alex Moreno

That's you in this demo: Head of Platform Engineering at [[brightwater-labs]]. Four platforms, four initiatives, one very full calendar.

## Involvement
""",
        "wiki/people/marta-oliveira.md": f"""---
type: person
title: Marta Oliveira
role: VP Engineering
org: "[[brightwater-labs]]"
works_with: ["[[Ravi Menon]]"]
tags: [leadership]
created: {d(-56)}
updated: {d(-6)}
---
# Marta Oliveira

VP Engineering at [[brightwater-labs]] and the owner's manager. Chairs the [[atlas]] steering group.

- Prefers a one-page written update before every steering meeting, sent the day before.
- Cares most about the buoy data arriving on time for port customers; cost comes second, but [[kelp]] is on her quarterly goals.
- Sailed the Fastnet race twice; any sailing analogy lands well.

## Involvement
""",
        "wiki/people/ravi-menon.md": f"""---
type: person
title: Ravi Menon
role: Finance business partner
org: "[[brightwater-labs]]"
tags: [finance]
created: {d(-56)}
updated: {d(-4)}
---
# Ravi Menon

Finance business partner for Engineering. Owns the cloud budget line and runs the monthly [[finops]] review.

- Wants every saving in [[kelp]] backed by an invoice line, not an estimate.
- Asked for the [[cirrus-q4-invoice-summary]] to be reconciled before the vendor renewal.

## Involvement
""",
        "wiki/people/lena-fischer.md": f"""---
type: person
title: Lena Fischer
role: Tech lead, Tidepool
org: "[[brightwater-labs]]"
reports_to: "[[Marta Oliveira]]"
works_with: ["[[Priya Raman]]", "[[Aiko Tanaka]]"]
tags: [data]
created: {d(-56)}
updated: {d(-6)}
---
# Lena Fischer

Tech lead of [[tidepool]], the data lake every buoy reading lands in. Drives the technical side of [[atlas]].

- Strong opinions on [[data-contracts]]; wrote the first draft of the schema registry rules.
- Back from parental leave in January; Priya covers Tidepool reviews until then.

## Involvement
""",
        "wiki/people/priya-raman.md": f"""---
type: person
title: Priya Raman
role: Senior data engineer
org: "[[brightwater-labs]]"
reports_to: "[[Lena Fischer]]"
tags: [data]
created: {d(-55)}
updated: {d(-6)}
---
# Priya Raman

Senior data engineer on [[tidepool]]. Owns the tide-gauge pipeline migration in [[atlas]].

## Involvement
""",
        "wiki/people/tomas-reyes.md": f"""---
type: person
title: Tomás Reyes
role: Product owner, Harbor
org: "[[brightwater-labs]]"
works_with: ["[[Sam Okafor]]"]
tags: [product]
created: {d(-55)}
updated: {d(-1)}
---
# Tomás Reyes

Product owner of [[harbor]], the customer portal. Main contact for [[northsea-ports]].

## Involvement
""",
        "wiki/people/aiko-tanaka.md": f"""---
type: person
title: Aiko Tanaka
role: SRE lead
org: "[[brightwater-labs]]"
works_with: ["[[Lena Fischer]]", "[[Sam Okafor]]"]
tags: [sre]
created: {d(-55)}
updated: {d(-2)}
---
# Aiko Tanaka

SRE lead; owns [[beacon]] and the on-call rota. Introduced [[error-budgets]] last quarter.

## Involvement
""",
        "wiki/people/sam-okafor.md": f"""---
type: person
title: Sam Okafor
role: Security architect
org: "[[brightwater-labs]]"
tags: [security]
created: {d(-55)}
updated: {d(-2)}
---
# Sam Okafor

Security architect; owns [[anchor]], the identity platform. Led the review of the certificate incident ([[{d(-2)}-anchor-incident-review]]).

## Involvement
""",
        "wiki/people/jonas-berg.md": f"""---
type: person
title: Jonas Berg
role: Account manager
org: "[[cirrus-cloud]]"
tags: [vendor]
created: {d(-10)}
updated: {d(-4)}
---
# Jonas Berg

Account manager at [[cirrus-cloud]]. Offered a committed-use discount if we sign the renewal before quarter end.

## Involvement
""",
        "wiki/people/ingrid-solberg.md": f"""---
type: person
title: Ingrid Solberg
role: Head of digital operations
org: "[[northsea-ports]]"
tags: [customer]
created: {d(-1)}
updated: {d(-1)}
---
# Ingrid Solberg

Head of digital operations at [[northsea-ports]], our largest customer. Wants single sign-on into [[harbor]] for her 300 harbour pilots.

## Involvement
""",
    }

    orgs = {
        "wiki/orgs/brightwater-labs.md": f"""---
type: org
title: Brightwater Labs
tags: [us]
created: {d(-56)}
updated: {d(-56)}
---
# Brightwater Labs

Our company: 140 people building autonomous ocean buoys (the "Kittiwake" fleet, 420 buoys at sea) and selling wave, tide and water-quality data to ports and coastal agencies.
""",
        "wiki/orgs/cirrus-cloud.md": f"""---
type: org
title: Cirrus Cloud
tags: [vendor]
created: {d(-10)}
updated: {d(-4)}
---
# Cirrus Cloud

Our main cloud vendor. Contract renews at quarter end; contact [[Jonas Berg]]. See [[cirrus-q4-invoice-summary]] and [[object-storage-options]].
""",
        "wiki/orgs/northsea-ports.md": f"""---
type: org
title: Northsea Ports
tags: [customer]
created: {d(-1)}
updated: {d(-1)}
---
# Northsea Ports

Our largest customer (four harbours, 31% of revenue). Uses [[harbor]] dashboards for berthing decisions. Contact: [[Ingrid Solberg]].
""",
    }

    platforms = {
        "wiki/platforms/tidepool.md": f"""---
type: platform
title: Tidepool
status: amber
status_reason: Storage costs 34% over budget since the fleet doubled its sampling rate
status_date: {d(-4)}
trend: down
goal: Every buoy reading queryable within 5 minutes, at under 2 cents per buoy-hour
team:
  - {{person: "[[Lena Fischer]]", role: Tech lead}}
  - {{person: "[[Priya Raman]]", role: Senior data engineer}}
technologies: [Iceberg, Kafka, Trino, Python]
repositories: ["https://git.example.com/brightwater/tidepool"]
connects_to: ["[[beacon]]", "[[harbor]]"]
---
# Tidepool

## Status

Amber: storage spend is 34% over budget after the fleet moved to 1 Hz sampling ([[{d(-4)}-kelp-cost-review]], [[cirrus-q4-invoice-summary]]). Ingest latency is healthy at 2.1 min p95.

## Facts

- Storage spend is 34% over budget [[{d(-4)}-kelp-cost-review]] 📅 {d(-4)} ^c-tp34
- ~~Storage spend is 20% over budget~~ 📅 {d(-40)} (superseded by c-tp34) ^c-tp20
- Object storage costs €29.8k a month [[cirrus-q4-invoice-summary]] 📅 {d(-10)} ^c-tpos
- Ingest latency is 2.1 min at p95 📅 {d(-4)} ^c-tplt
- Raw readings stay in hot storage for a year 📅 {d(-200)} ^c-tprt

## Goal

Every buoy reading queryable within 5 minutes, at under 2 cents per buoy-hour.

## Profile

## Initiatives

## Recent decisions

- Move raw readings older than 90 days to cold storage ([[{d(-4)}-kelp-cost-review]]).

## Next steps

- Compaction job for small Iceberg files (Priya).
- Retention policy proposal to [[Marta Oliveira]].

## Risks and issues

- Cold-storage retrieval fees could eat the saving if analysts query old data often.
- Schema drift from the new Kittiwake firmware; see [[data-contracts]].

## Open actions

## Meetings

## Network diagram
""",
        "wiki/platforms/beacon.md": f"""---
type: platform
title: Beacon
status: green
status_reason: Alert noise down 41% since the error-budget alerts went live
status_date: {d(-2)}
trend: up
goal: Page a human only when a customer would notice
team:
  - {{person: "[[Aiko Tanaka]]", role: Owner}}
technologies: [Prometheus, Grafana, PagerDuty]
connects_to: ["[[tidepool]]", "[[anchor]]"]
---
# Beacon

## Status

Green: alert noise is down 41% since multi-window burn-rate alerts replaced the old thresholds ([[{d(-2)}-anchor-incident-review]]).

## Goal

Page a human only when a customer would notice.

## Profile

## Initiatives

## Recent decisions

- Certificate expiry gets its own alert, 21 and 7 days ahead ([[{d(-2)}-anchor-incident-review]]).

## Next steps

- Publish the [[error-budgets]] dashboard to the whole engineering org.

## Risks and issues

- On-call rota is thin over the holidays: two people cover three weeks.

## Open actions

## Meetings

## Network diagram
""",
        "wiki/platforms/anchor.md": f"""---
type: platform
title: Anchor
status: red
status_reason: An expired signing certificate locked customers out of Harbor for 47 minutes
status_date: {d(-2)}
trend: down
goal: One identity for staff, customers and buoys, with no manual secrets
team:
  - {{person: "[[Sam Okafor]]", role: Owner}}
  - {{person: "[[Aiko Tanaka]]", role: SRE}}
technologies: [Keycloak, Vault, Terraform]
connects_to: ["[[harbor]]"]
---
# Anchor

## Status

Red: on {d(-3)} the SAML signing certificate expired and [[harbor]] logins failed for 47 minutes ([[{d(-2)}-anchor-incident-review]]). Rotation is still manual.

## Goal

One identity for staff, customers and buoys, with no manual secrets.

## Profile

## Initiatives

## Recent decisions

- Automate certificate rotation before any new SSO customer goes live ([[{d(-2)}-anchor-incident-review]]).

## Next steps

- Rotation runbook, then automation in Terraform.

## Risks and issues

- Two more certificates expire within 30 days and rotation is still manual.
- [[compass]] depends on Anchor being boring again.

## Open actions

## Meetings

## Network diagram
""",
        "wiki/platforms/harbor.md": f"""---
type: platform
title: Harbor
status: green
status_reason: Berthing dashboard shipped to Northsea Ports on time
status_date: {d(-1)}
trend: flat
goal: Customers see the sea state at their berths, live, from any device
team:
  - {{person: "[[Tomás Reyes]]", role: Product owner}}
technologies: [TypeScript, React, GraphQL]
connects_to: ["[[tidepool]]", "[[anchor]]"]
---
# Harbor

## Status

Green: the berthing dashboard shipped and [[northsea-ports]] use it daily ([[{d(-1)}-northsea-ports-check-in]]).

## Goal

Customers see the sea state at their berths, live, from any device.

## Profile

## Initiatives

## Recent decisions

- SSO for customer staff goes into [[compass]], not a Harbor-only login.

## Next steps

- Offline mode for pilots' tablets.

## Risks and issues

- Login depends on [[anchor]]; the certificate outage hit Harbor first.

## Open actions

## Meetings

## Network diagram
""",
    }

    # Each initiative's tasks: (id, text, owner, due, platform, added, done),
    # where due, added and done are days from today (done None: still open).
    # The pages are committed again as the weeks go by, so the progress
    # dashboards have a real history to draw: tasks appear, then get ticked.
    task_plan: dict[
        str, list[tuple[str, str, str, int, str | None, int, int | None]]
    ] = {
        "atlas": [
            (
                "at05",
                "Inventory every on-prem ingest job",
                "Priya Raman",
                -50,
                "tidepool",
                -54,
                -50,
            ),
            (
                "at06",
                "Iceberg tables for wave readings",
                "Lena Fischer",
                -38,
                "tidepool",
                -54,
                -36,
            ),
            (
                "at07",
                "Schema registry in Tidepool",
                "Lena Fischer",
                -33,
                "tidepool",
                -54,
                -31,
            ),
            (
                "at01",
                "Wave pipelines live in Tidepool",
                "Priya Raman",
                -20,
                "tidepool",
                -54,
                -20,
            ),
            (
                "at08",
                "Ingest dashboards in Beacon",
                "Aiko Tanaka",
                -15,
                "beacon",
                -47,
                -13,
            ),
            (
                "at09",
                "Backfill last year's wave readings",
                "Priya Raman",
                -10,
                "tidepool",
                -40,
                -9,
            ),
            (
                "at02",
                "Sign off firmware 4.2 schema",
                "Lena Fischer",
                -2,
                "tidepool",
                -26,
                None,
            ),
            (
                "at03",
                "Start the 7-day tide-gauge dual-run",
                "Priya Raman",
                2,
                "tidepool",
                -19,
                None,
            ),
            (
                "at04",
                "Add ingest-lag alert for tide gauges",
                "Aiko Tanaka",
                5,
                "beacon",
                -19,
                None,
            ),
            (
                "at10",
                "Decommission plan for the on-prem cluster",
                "Alex Moreno",
                30,
                None,
                -11,
                None,
            ),
        ],
        "kelp": [
            (
                "kp05",
                "Cost dashboard per team",
                "Lena Fischer",
                -20,
                "tidepool",
                -40,
                -22,
            ),
            (
                "kp06",
                "Delete orphaned snapshots",
                "Priya Raman",
                -12,
                "tidepool",
                -33,
                -15,
            ),
            (
                "kp04",
                "Tag every bucket with a cost centre",
                "Lena Fischer",
                -8,
                "tidepool",
                -40,
                -8,
            ),
            (
                "kp03",
                "Iceberg compaction job",
                "Priya Raman",
                -1,
                "tidepool",
                -26,
                None,
            ),
            (
                "kp01",
                "Send Ravi the reconciled Q4 invoice",
                "Alex Moreno",
                0,
                None,
                -10,
                None,
            ),
            (
                "kp02",
                "Get Cirrus committed-use quote in writing",
                "Jonas Berg",
                3,
                None,
                -10,
                None,
            ),
            (
                "kp07",
                "Move raw readings older than 90 days to cold storage",
                "Priya Raman",
                14,
                "tidepool",
                -4,
                None,
            ),
            (
                "kp08",
                "Right-size the Spark cluster",
                "Lena Fischer",
                21,
                "tidepool",
                -4,
                None,
            ),
        ],
        "lighthouse": [
            ("lh03", "SLO for the Harbor API", "Aiko Tanaka", -40, "harbor", -54, -41),
            (
                "lh04",
                "SLO for the tide-alert service",
                "Aiko Tanaka",
                -34,
                "harbor",
                -54,
                -33,
            ),
            (
                "lh05",
                "Replace threshold alerts with burn-rate alerts",
                "Aiko Tanaka",
                -25,
                "beacon",
                -47,
                -24,
            ),
            (
                "lh06",
                "Incident review template",
                "Tomás Reyes",
                -16,
                "harbor",
                -40,
                -17,
            ),
            (
                "lh01",
                "Burn-rate alerts for Harbor",
                "Aiko Tanaka",
                -9,
                "beacon",
                -33,
                -9,
            ),
            ("lh07", "SLO dashboard in Beacon", "Aiko Tanaka", -5, "beacon", -26, -4),
            (
                "lh02",
                "Error-budget policy signed by product",
                "Tomás Reyes",
                7,
                "harbor",
                -19,
                None,
            ),
        ],
        "compass": [
            (
                "cp03",
                "SSO requirements from Northsea Ports",
                "Tomás Reyes",
                -14,
                "harbor",
                -19,
                -12,
            ),
            (
                "cp04",
                "Pick the SAML library for Anchor",
                "Sam Okafor",
                -6,
                "anchor",
                -11,
                -3,
            ),
            ("cp02", "SCIM provisioning spike", "Tomás Reyes", 12, "harbor", -8, None),
            (
                "cp01",
                "Rotation runbook for Anchor certificates",
                "Sam Okafor",
                -1,
                "anchor",
                -2,
                None,
            ),
        ],
    }
    # (from days ago, status): the latest entry not after the day wins.
    status_plan = {
        "atlas": [(-54, "green"), (-6, "amber")],
        "kelp": [(-40, "green"), (-26, "amber"), (-4, "red")],
        "lighthouse": [(-54, "amber"), (-19, "green")],
        "compass": [(-19, "amber")],
    }

    def tasks(slug: str, ago: int) -> str:
        lines = []
        for tid, text, owner, due, plat, added, done in task_plan[slug]:
            if added > -ago:
                continue
            mark = "x" if done is not None and done <= -ago else " "
            tags = f"#initiative/{slug}" + (f" #platform/{plat}" if plat else "")
            # a few show priority, repeat and snooze (Obsidian Tasks signs)
            signs = {
                "at03": " ⏫",
                "at04": " 🔼 🔁 every week",
                "at10": f" ⏳ {d(3)}",
            }.get(tid, "")
            lines.append(
                f"- [{mark}] {text} 👤 [[{owner}]] 📅 {d(due)}{signs} {tags} ^a-{tid}"
            )
        return "\n".join(lines) + "\n" if lines else "\n"

    def status(slug: str, ago: int) -> str:
        current = status_plan[slug][0][1]
        for since, value in status_plan[slug]:
            if since <= -ago:
                current = value
        return current

    def initiatives_at(ago: int) -> dict[str, str]:
        return {
            "wiki/initiatives/atlas.md": f"""---
type: initiative
title: Project Atlas
status: {status("atlas", ago)}
status_reason: Tide-gauge pipeline cutover slipped two weeks waiting on schema sign-off
status_date: {d(-6)}
trend: flat
phase: active
goal: Retire the on-prem ingest cluster and land every sensor stream in Tidepool
milestones:
  - {{name: Wave pipelines live, date: {d(-20)}}}
  - {{name: Tide-gauge cutover, date: {d(9)}}}
  - {{name: On-prem cluster off, date: {d(45)}}}
platforms:
  - platform: "[[tidepool]]"
    contacts: ["[[Lena Fischer]]", "[[Priya Raman]]"]
    topics: ["Iceberg tables", "schema registry"]
  - "[[beacon]]"
---
# Project Atlas

## Status

Amber: the wave pipelines are live, but the tide-gauge cutover slipped two weeks because the new firmware's schema is not signed off ([[{d(-6)}-atlas-steering]]).

## Goal

Retire the on-prem ingest cluster and land every sensor stream in [[tidepool]].

## Objectives

Stop paying for the on-prem cluster (€18k a month) and give analysts one place to query every reading. Keep data loss at zero during the cutover; customers must not notice.

## Scope

## People

- [[Marta Oliveira]] (sponsor)
- [[Ravi Menon]] (budget)

## Recent decisions

- Dual-run the tide-gauge pipeline for 7 days before cutover ([[{d(-6)}-atlas-steering]]).
- Adopt [[data-contracts]] for every new sensor type.

## Next steps

- Schema sign-off for firmware 4.2.
- Dual-run, then cutover.

## Risks and issues

- Firmware 4.2 schema still not signed off; every week of delay costs €4.5k of on-prem.
- Lena's leave in January leaves one reviewer.

## Meetings

## Network diagram

## Tasks

{tasks("atlas", ago)}""",
            "wiki/initiatives/kelp.md": f"""---
type: initiative
title: Kelp (cloud cost reduction)
status: {status("kelp", ago)}
status_reason: Spend is rising, not falling; the 20% target needs the storage tiering and the Cirrus renewal
status_date: {d(-4)}
trend: down
phase: active
goal: Cut cloud spend 20% by the end of next quarter without slowing data delivery
milestones:
  - {{name: Cirrus renewal signed, date: {d(18)}}}
  - {{name: Cold-storage tiering live, date: {d(30)}}}
platforms:
  - platform: "[[tidepool]]"
    contacts: ["[[Lena Fischer]]"]
    topics: ["storage tiering", "compaction"]
---
# Kelp (cloud cost reduction)

## Status

Red: last month's bill was up 12%, driven by Tidepool storage ([[cirrus-q4-invoice-summary]], [[{d(-4)}-kelp-cost-review]]).

## Facts

- Tidepool storage spend is 30% over budget [[cirrus-q4-invoice-summary]] [[tidepool]] 📅 {d(-10)} ^c-kp30
- Cirrus offers 18% off for a 3-year commitment [[{d(-4)}-kelp-cost-review]] 📅 {d(-4)} ^c-kp18

## Goal

Cut cloud spend 20% by the end of next quarter without slowing data delivery.

## Objectives

Tier storage, fix small-file bloat, and sign the Cirrus renewal with a committed-use discount. See [[object-storage-options]] and [[finops]].

## Scope

## People

- [[Ravi Menon]] (finance)
- [[Jonas Berg]] (vendor)

## Recent decisions

- Raw readings older than 90 days go to cold storage ([[{d(-4)}-kelp-cost-review]]).

## Next steps

- Get the committed-use quote in writing.

## Risks and issues

- The committed-use discount locks us in for 3 years just as [[object-storage-options]] shows cheaper alternatives.

## Meetings

## Network diagram

## Tasks

{tasks("kelp", ago)}""",
            "wiki/initiatives/lighthouse.md": f"""---
type: initiative
title: Lighthouse (observability)
status: {status("lighthouse", ago)}
status_reason: SLOs defined for all customer-facing services; burn-rate alerts live
status_date: {d(-2)}
trend: up
phase: active
goal: Every customer-facing service has an SLO and an error budget the team actually uses
platforms:
  - "[[beacon]]"
  - "[[harbor]]"
---
# Lighthouse (observability)

## Status

Green: all five customer-facing services have SLOs, and burn-rate alerts replaced the noisy thresholds ([[{d(-2)}-anchor-incident-review]]).

## Goal

Every customer-facing service has an SLO and an error budget the team actually uses.

## Objectives

Fewer pages, faster incident reviews, and a shared language with product about reliability ([[error-budgets]]).

## Scope

## People

- [[Tomás Reyes]] (product view of the SLOs)

## Recent decisions

- Error budget policy: a service that burns its budget freezes features for a week.

## Next steps

- Quarterly SLO review with product.

## Risks and issues

- Product has not yet agreed to the feature-freeze rule in writing.

## Meetings

## Network diagram

## Tasks

{tasks("lighthouse", ago)}""",
            "wiki/initiatives/compass.md": f"""---
type: initiative
title: Compass (customer SSO)
status: {status("compass", ago)}
status_reason: Planned; blocked until Anchor certificate rotation is automated
status_date: {d(-1)}
trend: flat
phase: planned
goal: Customer staff sign in to Harbor with their own company accounts
milestones:
  - {{name: Northsea Ports pilot, date: {d(40)}}}
platforms:
  - platform: "[[anchor]]"
    contacts: ["[[Sam Okafor]]"]
    topics: ["SAML", "SCIM"]
  - platform: "[[harbor]]"
    contacts: ["[[Tomás Reyes]]"]
---
# Compass (customer SSO)

## Status

Amber: planned, and gated on automated certificate rotation in [[anchor]] ([[{d(-2)}-anchor-incident-review]], [[{d(-1)}-northsea-ports-check-in]]).

## Goal

Customer staff sign in to [[harbor]] with their own company accounts.

## Objectives

Pilot with [[northsea-ports]] (300 harbour pilots), then offer it to every customer.

## Scope

## People

- [[Ingrid Solberg]] (pilot customer)

## Recent decisions

- Federate through Anchor rather than a Harbor-only login.

## Next steps

- SCIM provisioning spike.

## Risks and issues

- Anchor's manual certificate rotation; a second outage during the pilot would hurt the renewal.

## Meetings

## Network diagram

## Tasks

{tasks("compass", ago)}""",
        }

    # What the owner typed live (sealed captures). The first already has its
    # meeting page; the second ended today and waits for its notes.
    captures = {
        f"raw/meetings/{d(-6)}-atlas-steering.capture.md": f"""---
type: capture
title: "Atlas steering"
date: {d(-6)}
started: "10:00"
attendees: ["Marta Oliveira", "Lena Fischer", "Priya Raman", "Ravi Menon"]
status: sealed
ended: "10:45"
---

# Atlas steering

- [10:02:11] wave pipelines live, no data loss
- [10:09:40] 4.2 schema blocks tide gauges
- [10:15:02] Lena: 4.2 renames wave_ht to hs_m, adds a quality flag
- [10:21:37] Ravi: on-prem costs 4.5k a week, update the forecast
- [10:30:12] Marta ok with two weeks slip, not four
- [10:38:55] decision: dual-run tide gauges 7 days before cutover
- [10:41:20] every new sensor type gets a data contract
""",
        f"raw/meetings/{d(0)}-kittiwake-firmware-sync.capture.md": f"""---
type: capture
title: "Kittiwake firmware sync"
date: {d(0)}
started: "09:30"
attendees: ["Lena Fischer", "Tomás Reyes"]
event_id: "demo-kittiwake-sync"
status: sealed
ended: "09:55"
---

# Kittiwake firmware sync

- [09:31:05] 4.2 rollout: 40 of 120 buoys done
- [09:36:48] Tomás: battery drain on 4.2 is 6% higher, needs a look
- [09:42:10] Lena signs off the 4.2 schema by Friday
- [09:47:33] pause rollout on the North Sea fleet until the drain is understood
- [09:52:19] Tomás to share drain numbers tomorrow
""",
    }

    meetings = {
        f"wiki/meetings/{d(-6)}-atlas-steering.md": f"""---
type: meeting
title: Atlas steering
date: {d(-6)}
attendees: ["[[Marta Oliveira]]", "[[Lena Fischer]]", "[[Priya Raman]]", "[[Ravi Menon]]"]
status: final
initiatives: ["[[atlas]]"]
platforms: ["[[tidepool]]"]
---
# Atlas steering

## Summary

Wave pipelines are live. The tide-gauge cutover slips two weeks: firmware 4.2 changed the reading schema and nobody has signed it off.

## Decisions

- Dual-run the tide-gauge pipeline for 7 days before cutover.
- Every new sensor type gets a data contract ([[data-contracts]]).

## Discussion by topic

- [[Lena Fischer]]: the 4.2 schema renames `wave_ht` to `hs_m` and adds a quality flag (confirmed)
- [[Ravi Menon]]: each week on-prem costs €4.5k; wants the slip reflected in the forecast (confirmed)
- [[Marta Oliveira]]: fine with two weeks, not with four (confirmed)

## Action items

- [ ] Update the Atlas cost forecast for the slip 👤 [[Ravi Menon]] 📅 {d(1)} #initiative/atlas ^a-mt01

## Open questions

- Who signs off schemas while Lena is on leave?

## My notes

- [10:02:11] wave pipelines live, no data loss
- [10:09:40] 4.2 schema blocks tide gauges
""",
        f"wiki/meetings/{d(-4)}-kelp-cost-review.md": f"""---
type: meeting
title: Kelp cost review
date: {d(-4)}
attendees: ["[[Ravi Menon]]", "[[Lena Fischer]]", "[[Jonas Berg]]"]
status: final
initiatives: ["[[kelp]]"]
platforms: ["[[tidepool]]"]
---
# Kelp cost review

## Summary

Storage drove a 12% rise in last month's bill. Agreed to tier raw readings to cold storage after 90 days. Cirrus offered 18% off for a 3-year commitment.

## Decisions

- Raw readings older than 90 days move to cold storage.

## Discussion by topic

- [[Jonas Berg]]: 18% committed-use discount if signed before quarter end (confirmed)
- [[Lena Fischer]]: small Iceberg files double the object count; compaction should cut 15% (confirmed)
- [[Ravi Menon]]: needs savings tied to invoice lines (confirmed)

## Action items

- [ ] Model the 3-year commitment against the alternatives 👤 [[Alex Moreno]] 📅 {d(4)} #initiative/kelp ^a-mt02

## Open questions

- Do analysts query readings older than 90 days? Nobody knew.

## My notes

- [14:00:05] bill +12%, storage is most of it
- [14:21:33] Cirrus: 18% for 3 years
""",
        f"wiki/meetings/{d(-2)}-anchor-incident-review.md": f"""---
type: meeting
title: Anchor certificate incident review
date: {d(-2)}
attendees: ["[[Sam Okafor]]", "[[Aiko Tanaka]]", "[[Tomás Reyes]]"]
status: final
initiatives: ["[[compass]]", "[[lighthouse]]"]
platforms: ["[[anchor]]", "[[beacon]]", "[[harbor]]"]
---
# Anchor certificate incident review

## Summary

The SAML signing certificate expired; Harbor logins failed for 47 minutes. Blameless review: nothing alerted on expiry, and rotation is a manual, undocumented task.

## Decisions

- Certificate expiry alerts at 21 and 7 days in [[beacon]].
- Automate rotation before [[compass]] onboards any customer.

## Discussion by topic

- [[Sam Okafor]]: two more certificates expire within 30 days (confirmed)
- [[Aiko Tanaka]]: burn-rate alert fired after 4 minutes, which worked; expiry alert would have prevented it (confirmed)
- [[Tomás Reyes]]: Northsea Ports noticed; wants a note to Ingrid (confirmed)

## Action items

- [ ] Certificate expiry alerts at 21 and 7 days 👤 [[Aiko Tanaka]] 📅 {d(1)} #platform/beacon #platform/anchor ^a-mt03
- [ ] Send the incident summary to Ingrid 👤 [[Tomás Reyes]] 📅 {d(-1)} #platform/harbor ^a-mt04

## Open questions

- None.

## My notes

- [09:30:00] cert expired 06:12, fixed 06:59
""",
        f"wiki/meetings/{d(-1)}-northsea-ports-check-in.md": f"""---
type: meeting
title: Northsea Ports check-in
date: {d(-1)}
attendees: ["[[Ingrid Solberg]]", "[[Tomás Reyes]]"]
status: draft
initiatives: ["[[compass]]"]
platforms: ["[[harbor]]"]
---
# Northsea Ports check-in

## Summary

Ingrid is happy with the berthing dashboard, unhappy about the login outage, and keen to pilot SSO for her harbour pilots.

## Decisions

- Northsea Ports is the [[compass]] pilot customer.

## Discussion by topic

- [[Ingrid Solberg]]: pilots use the dashboard on every berthing; outage was noticed at the 06:30 shift change (confirmed)
- Renewal conversation starts next month (no speaker)

## Action items

- [ ] Share the SSO pilot plan with Ingrid 👤 [[Tomás Reyes]] 📅 {d(10)} #initiative/compass #platform/harbor

## Open questions

- Does Northsea Ports use Entra ID or Okta?

## My notes

- [16:00:12] dashboard: very happy
- [16:07:45] outage noticed at shift change
""",
    }

    concepts = {
        "wiki/concepts/data-contracts.md": f"""---
type: concept
title: Data contracts
created: {d(-55)}
updated: {d(-6)}
---
# Data contracts

An agreed, versioned schema between a producer (buoy firmware) and consumers ([[tidepool]] tables, [[harbor]] dashboards). Breaking changes need a new version and a migration window. Adopted for [[atlas]] after firmware 4.2 renamed fields without notice. Champion: [[Lena Fischer]].
""",
        "wiki/concepts/error-budgets.md": f"""---
type: concept
title: Error budgets
created: {d(-55)}
updated: {d(-2)}
---
# Error budgets

The share of failure an SLO allows (99.9% a month is about 43 minutes). Spend it on releases; when it is gone, reliability work comes first. Used by [[lighthouse]] and [[beacon]]. Introduced by [[Aiko Tanaka]].
""",
        "wiki/concepts/finops.md": f"""---
type: concept
title: FinOps
created: {d(-10)}
updated: {d(-4)}
---
# FinOps

Engineering and finance looking at the cloud bill together, monthly, line by line. At Brightwater: [[Ravi Menon]] runs it; [[kelp]] is its current big push.
""",
        "wiki/concepts/kittiwake-buoy.md": f"""---
type: concept
title: Kittiwake buoy
created: {d(-56)}
updated: {d(-6)}
---
# Kittiwake buoy

Our buoy: solar-powered, 1 Hz wave and tide sampling since firmware 4.0, water-quality sensors on 60 of the 420 units. Firmware 4.2 changes the reading schema ([[data-contracts]], [[atlas]]).
""",
    }

    source = {
        "raw/docs/cirrus-q4-invoice-summary.md": """# Cirrus Cloud: invoice summary, last quarter

| Line | Month 1 | Month 2 | Month 3 |
| --- | --- | --- | --- |
| Object storage | 21,400 | 24,900 | 29,800 |
| Compute | 31,200 | 30,800 | 31,500 |
| Network egress | 6,100 | 6,300 | 7,900 |
| Managed Kafka | 8,000 | 8,000 | 8,000 |
| Total (EUR) | 66,700 | 70,000 | 77,200 |
""",
        "raw/docs/tidepool-functional-design.md": """# Tidepool readings service: functional design

Team wiki, Tidepool space. Owner: Lena Fischer.

| Requirement | Issue | What |
| --- | --- | --- |
| R1 | TP-101 | Ingest every buoy topic from Kafka into Iceberg tables, partitioned by day |
| R2 | TP-118 | Compact small files nightly; target 256 MB |
| R3 | TP-124 | Serve recent readings: GET /buoys/{buoy_id}/readings?minutes=60 |
| R4 | TP-131 | Move raw readings older than 90 days to cold storage |
| R5 | TP-140 | Export a monthly retention report for analysts |
""",
        "wiki/sources/tidepool-functional-design.md": f"""---
type: source
title: "Tidepool readings service: functional design"
raw: raw/docs/tidepool-functional-design.md
platforms: ["[[tidepool]]"]
created: {d(-45)}
updated: {d(-6)}
---
# Tidepool readings service: functional design

The team wiki design for [[tidepool]], kept by [[Lena Fischer]].

- R1 (TP-101): ingest every buoy topic from Kafka into Iceberg tables, partitioned by day.
- R2 (TP-118): compact small files nightly, to about 256 MB each.
- R3 (TP-124): serve recent readings at `GET /buoys/{{buoy_id}}/readings` for [[harbor]] and [[beacon]].
- R4 (TP-131): move raw readings older than 90 days to cold storage.
- R5 (TP-140): export a monthly retention report for analysts.
""",
        "wiki/sources/cirrus-q4-invoice-summary.md": f"""---
type: source
title: Cirrus Cloud invoice summary, last quarter
raw: raw/docs/cirrus-q4-invoice-summary.md
created: {d(-10)}
updated: {d(-10)}
---
# Cirrus Cloud invoice summary, last quarter

- Total rose from €66.7k to €77.2k a month (+16% over the quarter).
- Object storage is the driver: €21.4k → €29.8k (+39%), tracking the 1 Hz sampling change in [[tidepool]].
- Compute is flat; egress jumped in month 3 when [[harbor]] launched the berthing dashboard.

Relevant to [[kelp]], [[cirrus-cloud]], [[finops]].
""",
    }

    analyses = {
        "wiki/analyses/object-storage-options.md": f"""---
type: analysis
title: Object storage options
created: {d(-3)}
updated: {d(-3)}
---
# Object storage options

Question: is the Cirrus 3-year commitment the cheapest way to hold [[tidepool]] data?

| Option | Cost / TB-month | Notes |
| --- | --- | --- |
| Cirrus standard (today) | €21 | no commitment |
| Cirrus, 3-year commit | €17 | 18% off, locked in |
| Cirrus cold tier | €4 | €9/TB to retrieve |
| Self-hosted (MinIO on leased disks) | €9 | needs 0.5 FTE |

Cold tiering after 90 days saves more than the commitment does, and the two combine. Recommendation for [[kelp]]: tier first, then negotiate a 1-year commitment with [[Jonas Berg]]. Sources: [[cirrus-q4-invoice-summary]], [[{d(-4)}-kelp-cost-review]].
""",
        "wiki/analyses/harbor-kickoff-draft.md": f"""---
type: analysis
title: Harbor kickoff (old draft)
created: {d(-120)}
updated: {d(-120)}
---
# Harbor kickoff (old draft)

Unfinished notes from the Harbor kickoff, superseded by the [[harbor]] page. Safe to delete.
""",
    }

    index = """# Index

Catalog of wiki pages: a [[link]] and a one-line summary each, grouped by category.

## Initiatives

- [[atlas]]: retire on-prem ingest, land everything in Tidepool
- [[kelp]]: cut cloud spend 20%
- [[lighthouse]]: SLOs and error budgets
- [[compass]]: customer SSO into Harbor

## Platforms

- [[tidepool]]: the data lake
- [[beacon]]: alerting and on-call
- [[anchor]]: identity
- [[harbor]]: customer portal

## People and orgs

- [[Marta Oliveira]], [[Ravi Menon]], [[Lena Fischer]], [[Priya Raman]], [[Tomás Reyes]], [[Aiko Tanaka]], [[Sam Okafor]], [[Jonas Berg]], [[Ingrid Solberg]]
- [[brightwater-labs]], [[cirrus-cloud]], [[northsea-ports]]

## Concepts

- [[data-contracts]], [[error-budgets]], [[finops]], [[kittiwake-buoy]]

## Sources and analyses

- [[cirrus-q4-invoice-summary]]: last quarter's cloud bill
- [[object-storage-options]]: is the 3-year commitment worth it?
"""

    log = f"""# Log

Append-only. Each entry starts with `## [YYYY-MM-DD] <op> | <title>`.

## [{d(-56)}] setup | Brightwater Labs, people and concepts
## [{d(-10)}] ingest | Cirrus Cloud invoice summary
## [{d(-6)}] meeting | Atlas steering
## [{d(-4)}] meeting | Kelp cost review
## [{d(-3)}] query | Object storage options
## [{d(-2)}] meeting | Anchor certificate incident review
## [{d(-1)}] meeting | Northsea Ports check-in
"""

    # Communities (F-023): groups that meet regularly on one subject, across
    # the initiatives and platforms.
    communities = {
        "wiki/communities/architecture-guild.md": f"""---
type: community
title: Architecture guild
aliases: [Arch guild, Architecture CoP]
purpose: Agree how Brightwater designs data flows and services, and keep the decisions written down as ADRs
format: Community of practice
cadence: Every other Thursday, 15:00
host: "[[Lena Fischer]]"
members:
  - {{person: "[[Alex Moreno]]", role: Sponsor}}
  - {{person: "[[Priya Raman]]", role: Note taker}}
  - "[[Sam Okafor]]"
  - "[[Tomás Reyes]]"
topics: [Data contracts, ADRs, Event-driven ingest, Cost-aware design]
channels: ["Chat: #architecture-guild", "Wiki: ARCH space"]
created: {d(-50)}
updated: {d(-7)}
---
# Architecture guild

## Purpose

One place where the platform teams agree how we design: [[data-contracts]] between buoys and [[tidepool]], how [[harbor]] reads from them, and what cost means for a design ([[finops]]). Every decision becomes an ADR.

## Members

## Recent decisions

- Every new service gets an ADR before its first release ([[{d(-7)}-architecture-guild]]).
- Data contracts are versioned; a breaking change needs a 30-day migration window ([[{d(-21)}-architecture-guild]]).

## Next steps

- [ ] Publish the ADR template in the ARCH space 👤 [[Priya Raman]] 📅 {d(3)} #community/architecture-guild ^a-gd01
- [ ] Write the ADR for the Tidepool cool tier 👤 [[Lena Fischer]] 📅 {d(9)} #community/architecture-guild #initiative/kelp #platform/tidepool ^a-gd02
- [x] Agree the data-contract versioning rule 👤 [[Lena Fischer]] #community/architecture-guild ^a-gd03

## Open actions

## Meetings

## Network diagram
""",
        "wiki/communities/reliability-forum.md": f"""---
type: community
title: Reliability forum
aliases: [SRE forum]
purpose: Learn from incidents across the platforms and share what keeps services up
format: Cross-team forum
cadence: Monthly, first Tuesday, 11:00
host: "[[Aiko Tanaka]]"
members:
  - "[[Sam Okafor]]"
  - "[[Alex Moreno]]"
  - {{person: "[[Tomás Reyes]]", role: Customer voice}}
topics: [Incident reviews, Alerting, Error budgets, On-call health]
channels: ["Chat: #reliability"]
created: {d(-48)}
updated: {d(-5)}
---
# Reliability forum

## Purpose

Once a month the on-call people from every platform walk through the month's incidents, agree what to alert on, and look after [[error-budgets]] together.

## Members

## Recent decisions

- Certificate and secret expiry alerts are a standard check on every platform ([[{d(-5)}-reliability-forum]]).

## Next steps

- [ ] Add expiry checks to the on-call runbook template 👤 [[Sam Okafor]] 📅 {d(-1)} #community/reliability-forum ^a-rf01

## Open actions

## Meetings

## Network diagram
""",
    }
    community_meetings = {
        f"wiki/meetings/{d(-21)}-architecture-guild.md": f"""---
type: meeting
title: Architecture guild
date: {d(-21)}
attendees: ["[[Lena Fischer]]", "[[Priya Raman]]", "[[Sam Okafor]]", "[[Alex Moreno]]"]
status: final
communities: ["[[architecture-guild]]"]
---
# Architecture guild

## Summary

Firmware 4.2 renamed fields without notice. The guild agreed that data contracts are versioned and that a breaking change needs a 30-day migration window.

## Decisions

- Data contracts are versioned; breaking changes get a new version and 30 days to migrate.

## Discussion by topic

- [[Lena Fischer]]: the 4.2 rename cost two days of [[tidepool]] backfill (confirmed)
- [[Sam Okafor]]: [[anchor]] wants the same rule for its token claims (confirmed)

## Action items

- [x] Agree the data-contract versioning rule 👤 [[Lena Fischer]] #community/architecture-guild

## Open questions

- None.

## My notes

- [15:02:10] 4.2 rename: two days of backfill
""",
        f"wiki/meetings/{d(-7)}-architecture-guild.md": f"""---
type: meeting
title: Architecture guild
date: {d(-7)}
attendees: ["[[Lena Fischer]]", "[[Priya Raman]]", "[[Tomás Reyes]]", "[[Alex Moreno]]"]
status: final
communities: ["[[architecture-guild]]"]
initiatives: ["[[kelp]]"]
---
# Architecture guild

## Summary

ADRs for every new service, starting with the [[tidepool]] cool tier that [[kelp]] needs.

## Decisions

- Every new service gets an ADR before its first release.

## Discussion by topic

- [[Priya Raman]]: will put an ADR template in the ARCH space (confirmed)
- [[Tomás Reyes]]: customers ask why dashboards lag; an ADR for the cool tier should say what it does to read times (confirmed)

## Action items

- [ ] Publish the ADR template in the ARCH space 👤 [[Priya Raman]] 📅 {d(3)} #community/architecture-guild

## Open questions

- Does the cool tier change [[harbor]] read times?

## My notes

- [15:05:41] ADR per new service
""",
        f"wiki/meetings/{d(-5)}-reliability-forum.md": f"""---
type: meeting
title: Reliability forum
date: {d(-5)}
attendees: ["[[Aiko Tanaka]]", "[[Sam Okafor]]", "[[Alex Moreno]]"]
status: final
communities: ["[[reliability-forum]]"]
platforms: ["[[anchor]]", "[[beacon]]"]
---
# Reliability forum

## Summary

The month's incidents: one near miss on an expiring secret in [[beacon]]. The forum made expiry checks a standard on every platform.

## Decisions

- Certificate and secret expiry alerts are a standard check on every platform.

## Discussion by topic

- [[Aiko Tanaka]]: burn-rate alerts caught both pages this month (confirmed)
- [[Sam Okafor]]: will add expiry checks to the runbook template (confirmed)

## Action items

- [ ] Add expiry checks to the on-call runbook template 👤 [[Sam Okafor]] 📅 {d(-1)} #community/reliability-forum

## Open questions

- None.

## My notes

- [11:04:20] beacon secret: 9 days left when spotted
""",
    }

    overview = """# Overview

Platform Engineering at [[brightwater-labs]]: four platforms, four initiatives, and two communities that cut across them: the [[architecture-guild]] and the [[reliability-forum]]. The big themes this quarter are finishing [[atlas]], getting [[kelp]] back on track, and making [[anchor]] boring again before [[compass]].

## Initiatives

## Platforms

## Communities
"""

    def pick(src: dict[str, str], *keys: str) -> dict[str, str]:
        return {k: v for k, v in src.items() if any(x in k for x in keys)}

    batches: list[tuple[int, str, dict[str, str]]] = [
        (
            56,
            "setup: Brightwater Labs, team and concepts",
            {
                **orgs,
                **pick(
                    people,
                    "alex",
                    "marta",
                    "ravi",
                    "lena",
                    "priya",
                    "tomas",
                    "aiko",
                    "sam",
                ),
                **pick(concepts, "data-contracts", "error-budgets", "kittiwake"),
                "wiki/overview.md": overview,
                **analyses_old(analyses),
            },
        ),
        (55, "platforms: Tidepool, Beacon, Anchor, Harbor", platforms),
        (
            50,
            "communities: Architecture guild, Reliability forum",
            communities,
        ),
        (
            21,
            "meeting: Architecture guild",
            pick(community_meetings, f"{d(-21)}-architecture"),
        ),
        (
            7,
            "meeting: Architecture guild",
            pick(community_meetings, f"{d(-7)}-architecture"),
        ),
        (5, "meeting: Reliability forum", pick(community_meetings, "reliability")),
        (
            54,
            "initiatives: Atlas, Kelp, Lighthouse, Compass",
            initiatives_at(54),
        ),
        (
            10,
            "ingest: Cirrus Cloud invoice summary",
            {**source, **pick(people, "jonas"), **pick(concepts, "finops")},
        ),
        (6, "meeting capture: Atlas steering", pick(captures, "atlas-steering")),
        (6, "meeting: Atlas steering", pick(meetings, "atlas-steering")),
        (4, "meeting: Kelp cost review", pick(meetings, "kelp-cost-review")),
        (3, "query: object storage options", pick(analyses, "object-storage")),
        (2, "meeting: Anchor certificate incident review", pick(meetings, "anchor")),
        (
            1,
            "meeting: Northsea Ports check-in (draft)",
            {**pick(meetings, "northsea"), **pick(people, "ingrid")},
        ),
        (0, "index and log", {"wiki/index.md": index, "wiki/log.md": log}),
        (0, "meeting capture: Kittiwake firmware sync", pick(captures, "kittiwake")),
    ]
    # Weekly-ish task updates on the initiative pages, then today's state.
    for ago in (47, 40, 33, 26, 19, 15, 12, 9, 8, 4, 3, 2, 0):
        batches.append((ago, "tasks: progress on the initiatives", initiatives_at(ago)))
    batches.sort(key=lambda b: -b[0])  # stable: same-day batches keep their order
    return batches


def analyses_old(analyses: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in analyses.items() if "kickoff" in k}
