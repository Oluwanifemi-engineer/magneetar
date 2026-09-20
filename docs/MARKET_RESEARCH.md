# Magneetar — Market Research: is there a problem worth solving?

**Asked:** 2026-09-20 · **Method:** secondary research, primary sources cited inline
**Question:** Are we solving a real problem, or building something impressive nobody needs?

---

## Verdict in one paragraph

**The problem is real, enormous and worsening — and the specific thing Magneetar was built to
do is the part being commoditised fastest.** Phone theft is Nigeria's most common individual
crime: 25.35 million cases in twelve months, 11.7 % recovery. That is a genuine, brutal,
underserved pain. But **tracking** — the feature the product leads with — is now free, built
into Android, and works with the phone powered off; and **device blocking**, the most effective
actual remedy, was taken over by the Nigerian state in September 2026 via a central IMEI
register. Two forces arrived at once and squeezed the consumer anti-theft-app proposition from
both sides. What remains underserved is not tracking. It is **(a) devices sold on credit that
financiers need to control, and (b) the evidence and paperwork a theft victim needs to make the
system work for them.** Both are places where being a *software product with an owner dashboard*
is an advantage rather than a duplicate.

---

## 1. The scale of the problem — measured

### Nigeria

| Metric | Figure | Source |
|---|---|---|
| Phone thefts, May 2023 – Apr 2024 | **25,354,417** — the most common individual crime | NBS, *Crime Experience and Security Perception Survey* |
| Nigerians victimised | **17.97 million** | NBS via BusinessDay |
| Rate | **2,854 thefts per hour** | NBS via BusinessDay |
| Prevalence rate | 13.8 % | NBS |
| Reported to police | 90 % | NBS |
| **Recovered** | **11.7 %** | NBS via BusinessDay |
| Where it happens | 70 % at home or in a public place | NBS |
| Phone price change 2022–2023 | **+86 %** | BusinessDay |

Two details matter more than the headline. First, **90 % of victims report the crime and 88 %
still lose the phone** — the failure is not detection or reporting, it is what happens *after*
the report. One victim quoted in BusinessDay **paid ₦5,000 to file a complaint**. Second, a
Kano study put recovery at 12.5 % with 87.5 % saying the authorities did nothing — the pattern
is consistent, not a one-off survey artefact.

### Global

| Metric | Figure | Source |
|---|---|---|
| Phones stolen per year, worldwide | ~45 million | industry estimates, 2022 (+15 %) |
| United States, 2023 | 1.4 million | crisis24 |
| US owners who have had a phone stolen | 1 in 10 | Knight/ICFJ investigation |
| London, one year | ~80,000 | NYT, Oct 2025 |
| London, 2017–Feb 2024 | 587,498 stolen · **13,998 recovered (~2.4 %)** | UK figures via MP statement |
| Willingness to pay, victims | **a third would pay $1,000 to recover their phone's *information*** | Trustonic/TRUSTONIC opinion |
| Where stolen phones go | China, Dubai, Algeria | Prey, crisis24 |

**Read the last two rows together.** Recovery rates of 2–12 % are the norm in rich countries
too, so this is not a Nigerian enforcement failure — it is a structural property of phone
theft. And when victims were asked what they would pay for, the $1,000 figure attaches to
**information**, not to the handset.

---

## 2. The competitive reality — what arrived while we were building

This is the part that decides the product, and it was not in any prior document.

### 2.1 Google took the tracking job, and made it better than ours

**Google Find Hub / Find My Device** is free, pre-installed, and rated 4.2 by 1.68 million
users. It provides offline finding — with Android 15's *Powered Off Finding*, a phone can be
located while switched off — plus remote lock with a custom password, on-screen messages to
whoever holds the device, and remote erase.

Magneetar's headline promise is "when your phone is stolen, it keeps reporting its location."
**That promise is now a free default that also works when the phone is off.** A consumer is
being asked to install an app requesting **32 permissions** — including SMS read/write,
install-packages, draw-over-other-apps and device admin — to duplicate a zero-permission,
zero-install feature they already have.

### 2.2 The state took the blocking job — and it is the job that works

On **9 September 2026**, the NCC announced a Device Management System backed by a **Central
Equipment Identity Register (CEIR)**, with **6 October 2026** as the deadline to register
devices already in stock. Unregistered handsets will **not operate on Nigerian networks**, and
**reported-stolen IMEIs can be blocked nationwide** — so swapping the SIM does not help.

Industry guidance is blunt that blocking, not chasing, is the effective remedy: blacklisting
renders a phone *"a brick — unable to connect to any carrier network, worthless on the resale
market."* Recovery advice to victims is equally blunt: *"never attempt to physically recover a
stolen device — file a police report."*

Tanzania and Ghana are building the same registers. **This is a continent-wide shift toward
state-run device identity**, and it is the single most important fact for this product.

### 2.3 Competitors in the paid anti-theft niche are small

Cerberus — a mature, well-regarded paid anti-theft app — has **2,468 ratings**. Life360 has
5.2 million, but it sells *family location and peace of mind*, not theft recovery, and its
subscription is openly resented. The paid consumer anti-theft category is not a large market
with room for another entrant; it is a small market next to a free first-party default.

---

## 3. Where value actually remains

Three needs survive the squeeze. Each is evidenced, not hypothesised.

### 3.1 Devices sold on credit — the strongest, most immediate demand

Nigeria runs on "pay small small." The operators are established and numerous: **M-KOPA**
(which already lists *Device Protection* as a product line), **CDcare** (8-month plans),
**Credlock** ("Africa's leading device finance marketplace"), **Watu Nigeria**, **SES/Samsung**,
**CreditDirect** — and the model is proven in Kenya as *lipa mdogo mdogo*.

Their problem is not theft detection. It is **asset control**: a financed phone that is not
paid for, or that walks away, or that is reported stolen. An entire vendor category exists to
serve exactly this — *Smart Mobile Finance* sells a device lock that lets a retailer "block,
track, and unblock devices based on payments," and published on this topic as recently as
**15 September 2026**.

Why this fits Magneetar unusually well:

- The **financier enrols the device**, not the frightened end user — the 32-permission problem
  becomes a contract term, not a consumer decision
- The **financier pays**, per device, and already budgets for loss and default
- Magneetar already has the hard parts: **persistence that survives reboots and OEM battery
  killers, Device Admin, remote lock/wipe, and a dashboard** — this is a control-and-recovery
  product, which is precisely what a financed-device operator buys
- Distribution is B2B and repeatable, instead of consumer marketing against a free Google app

### 3.2 The paperwork a victim cannot produce — timely, and underserved

NCC's own rules make **a police report** the route to blacklisting. So the victim's journey is:
report → document the device → blacklist → hope. Everything in that chain is a paperwork and
evidence problem, and Nigeria's victims today pay ₦5,000 to file a report with no evidence
package attached.

Magneetar already builds the differentiated asset here: an **evidence log** with device
identity, location timeline, capture, and an **evidence PDF** — the thing you attach to a police
report or an insurance claim. Against 25 million annual thefts, "produce a complete, credible
theft evidence package" is a concrete, defensible job that Google does not do and the NCC's
register does not provide.

### 3.3 Where the tracking data still pays: proving a device is *not* stolen

The used-phone market is where stolen devices surface. **18 % of Nigerian respondents bought
their current phone second-hand in 2024 — among the highest rates GSMA measured** — mostly
through informal markets (Computer Village in Lagos, plus Kano, Aba, Port Harcourt), which the
GSMA flags for counterfeits, hidden defects and "software modification." Buyers are already
told to check IMEIs, and services such as Veriphye and CheckMEND exist to sell that check.

With CEIR registration becoming mandatory, every second-hand transaction gains a verification
step. That is a demand Magneetar's device-identity data could serve — **prove ownership and
provenance** — and it is the opposite of the theft-chasing product.

---

## 4. What this means for the product

| Product idea | Verdict |
|---|---|
| Consumer anti-theft app, sold to individuals on tracking | **Weak.** Duplicates a free default, demands 32 permissions, competes with Find Hub in an offline-finding world |
| Consumer app relying on "we'll help you recover it" | **Weak.** 2–12 % recovery is structural; industry advice is *don't* attempt recovery |
| Remote lock/wipe as the core | **Moderate.** Real, but Google provides it free |
| **Device control + recovery for financed/second-hand sellers** | **Strong.** Real budget, existing vendor category, fits existing engineering, solves distribution and permissions |
| **Theft evidence package for claims and blacklisting** | **Strong and timely.** NCC's blacklist process needs exactly this; Google does not do it |
| Ownership/provenance verification for used-phone sales | **Promising.** A new regulatory step creates a new transaction |
| Guardian mesh, family circles, WhatsApp/USSD commands, iOS | **Not supported by any evidence here.** Deferred |

**The decisive reframe:** Magneetar is not an anti-theft app. It is **device control and
evidence software for whoever is financially exposed to a phone** — a financier, a retailer, an
insurer, or a victim filing a claim. That framing survives Google, and it survives the NCC.
The current framing does neither.

---

## 5. What would falsify this — and how to check it in two weeks

This research is secondary. It establishes that the problem is real and where the value
probably is; it does **not** establish that anyone will pay. Five conversations falsify or
confirm it faster than any further desk research:

1. **Three or more device financiers / large retailers** (M-KOPA, CDcare, Credlock, Watu, or a
   Computer Village cluster of sellers): how many devices do you lose to non-payment or theft
   per month, what does each loss cost, what do you use for device control today, and what
   would you pay per device?
2. **Two or more theft victims** (recent, within a year): what did you do first, what did the
   police ask you for, what did you wish you had, and what did you lose beyond the handset?
3. **One used-phone buyer and one seller**: how do you verify a device today, and what would
   make you trust it more?
4. **One NCC/CEIR-adjacent player or telco compliance contact**: what does the 6 October 2026
   registration regime require of sellers in practice, and where does the workflow break?

**Falsifiers to watch for:** financiers say losses are immaterial or already handled by
existing device-lock vendors; victims say they never filed and never would; no one can name a
budget line. If that is what we hear, the honest answer is that Magneetar should not proceed —
and that is a real possible outcome worth finding out in two weeks rather than two years.

## 6. The genuinely unsolved problem — the one asymmetry in the data

Everything in §3 is *underserved*. This is different: a capability that provably works, that
is implemented on one platform, is missing on the platform that holds ~80 % of this market,
and is **not sold to individuals at all**.

### 6.1 The proof that it works: Apple's Activation Lock

Binding a phone to its owner so that a thief cannot reuse or resell it is the only
intervention in this research with a **measured effect on theft itself** — as opposed to on
recovery, which is 2–12 % everywhere and largely outside anyone's control.

| Measure | Result |
|---|---|
| iPhone thefts, first 6 months after iOS 7 Activation Lock | **−38 %** (−24 % London) |
| iPhone thefts, 12 months (NYC / San Francisco / London) | **−25 % / −40 % / −50 %** |
| Verdict | US FCC reported it as *significantly* reducing theft |

Note what this is: not detection, not tracking, not a better app. **Removing the incentive.**
A phone that is worthless to a thief is a phone nobody steals.

### 6.2 Android has no consumer equivalent — and its protection is porous

Google's Factory Reset Protection is not Activation Lock, and the difference is documented on
Google's own developer site: **"Factory reset protection is disabled if OEM unlocking is enabled
in Developer Options."** Bypass guides, tools and paid unlockers for FRP are abundant and
long-standing. The practical consequence: **a stolen Android keeps its resale value**, which is
why thieves take Android phones.

### 6.3 The mechanism that *would* match it exists — and is enterprise-only

The capability that closes this gap is **Android Device Owner / fully managed provisioning**,
which MDM vendors document as able to **prevent factory reset entirely** on a managed device —
the thief cannot wipe it back to a sellable state.

The market for it is exclusively **IT departments**: Miradore, ManageEngine, LogMeIn, 42Gears,
NinjaOne and every other MDM. **No consumer can buy "my phone cannot be stolen from me" as a
product.** The only non-enterprise commercial users are device *financiers*, and they deploy it
for **default enforcement** — protecting the seller's balance sheet, not the owner's phone.

That gap is real, and it is not congestion:

- The technology is proven, available, and already in this codebase's competence
  (persistence, Device Admin, OEM survival)
- The beneficiary is different from every incumbent: the *owner*, not the lender
- Google does not offer it to consumers; Apple offers it only inside its own walled garden
- It attacks the *incentive* to steal rather than the *recovery* of a phone already gone — the
  only lever with measured effect

### 6.4 The hard part — and it is a real one

**Device Owner can only be set during initial device setup**, before any accounts are added.
There is no retrofit. So this product cannot be an app someone installs on a phone they have
been using for a year — it must win **the provisioning moment**, or be applied to a phone that
has just been factory reset on purpose.

That is not a small problem; it is *the* problem. It also, usefully, points at where such a
moment genuinely occurs at scale: a phone being set up for the first time, whether at purchase,
at a shop, or by a financier before hand-over.

### 6.5 What would falsify this wedge

1. **Play policy** — can a Device Owner / DPC app ship on Play for consumers at all, or does it
   require enterprise distribution? Unverified and decisive.
2. **Parts value** — in the Nigerian resale market, does a phone that cannot be reset still hold
   value as parts? If yes, deterrence is partial.
3. **Owner tolerance** — will people accept a phone they cannot factory reset themselves, with
   release held by the owner's own key? This is the adoption question.
4. **Abuse perception** — the same capability resembles stalkerware. It must be owner-consented,
   owner-controlled and non-transferable, or it becomes a liability rather than a product.

### 6.6 Second candidate, worth noting

A LinkedIn claim of **~80 % recovery using private (non-police) actors**, against 11.7 % through
the police, plus an Ibadan study finding **68 % of victims would put themselves in danger to
retrieve a device**, suggests a genuine unmet need for **professional recovery assistance** — a
service, not an app. Less defensible as software; worth testing in the same conversations.

---

## 7. Sources

- NBS, *Crime Experience and Security Perception Survey* (May 2023–Apr 2024), via BusinessDay,
  "Nigeria records nearly 3,000 phone thefts per hour in one year" (24 Dec 2024)
- Ecofin Agency, "Nigeria Moves to Block Unregistered Devices From Its Networks" (11 Sep 2026)
- NCC, DMS/CEIR press materials; developingtelecoms (11 Sep 2024); mobileidworld (13 Oct 2025)
- GSMA, cited in Ecofin Agency: 18 % of Nigerian respondents bought second-hand (2024)
- NYT, "London Became a Global Hub for Phone Theft" (Oct 2025 / Jan 2026); crisis24 (Dec 2024)
- Trustonic, "Smartphone Crime Is Growing" (2019); Prey, "Where Does Phone Theft Happen the Most"
- Google Play listings for Find Hub, Cerberus, Life360
- Smart Mobile Finance, "Device Lock: Protecting Retailers from Costly Defaults in Africa"
  (15 Sep 2026); M-KOPA Nigeria; CDcare; Credlock; Watu Nigeria
- afrjournals, "Patterns and Trends of Mobile Phone Theft … Ibadan" (2025); Academia.edu,
  "Prevalence of Mobile Phone Theft … Kano Metropolis"
