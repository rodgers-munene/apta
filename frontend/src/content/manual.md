# Using Apta

Apta finds job postings for you, writes a version of your CV for each one, and keeps track of what you applied to. You check every CV before it goes anywhere: Apta never applies for you.

This manual is also in the app: tap **Help** in the top bar.

## 1. Getting in

Apta is private: only people the admin (the person who runs Apta) has invited can sign in, with their Google account.

1. **Tell the admin which Google account you'll use.** They invite that address. Any other account is turned away.
2. **Open Apta.** The admin sends you its address; it ends in `.duckdns.org`. Bookmark it, or on a phone use "Add to Home Screen".
3. **Sign in with Google**, using the invited account. Google may say the app is unverified or in testing: that's expected for a small private app, so continue. You stay signed in for 30 days.

![The sign-in page](../frontend/public/help/signin.png)

**If it doesn't work:**

- "That Google account isn't invited": you used another Google account. Sign out of Google or pick the right account, or ask the admin to invite this one.
- Google says you don't have access ("Access blocked" or "has not completed the Google verification process"): the admin still needs to add you on Google's side too. Ask them.
- "The sign-in took too long": start again from the Apta page, in one tab.
- "Too many sign-in attempts": wait 10 minutes, then try again.

## 2. First time: your CV and what you're looking for

The first time you sign in, Apta asks for two things.

1. **Your CV**, as a PDF or Word file. Apta reads it into a form. Check every field: names of employers, dates, and the bullet points under each role. Fill in anything it marks as missing, then **Save**. Everything Apta writes later comes from this CV, so it's worth getting right. Put everything in it: every job, project and achievement, even the ones that don't fit most postings. For each job Apta picks only the roles that fit (always keeping your most recent one), so a long CV doesn't make long applications.
2. **What you're looking for:** job titles, level (junior, mid…), whether you only want remote work, any cities you could work in, and companies to watch. Then tap **Save and find jobs**. The first search takes a few minutes.

You can change both later in **Settings** (CV under "Master CV", the search under "Search preferences").

## 3. The daily flow

Every morning Apta fetches new postings and scores them. If you like, it can also tailor the best few for you, so they're ready when you look: set how many in Settings → Auto-tailor.

### Queue: pick a job

The **Queue** lists the jobs to look at, best first. Each card shows the job, its status and its scores (see section 4).

- Tap **Tailor** to have Apta write a CV for that job. It takes under a minute.
- Tap **Reject** for a job you don't want. **Restore** brings it back.
- **Original posting ↗** opens the job ad where it was found.
- **New job** adds a posting you found yourself: its title, company, link and text.
- The Queue shows 50 jobs at a time. **Next** and **Previous** at the bottom move between pages; the top says which ones you're seeing, such as "51–100 of 342".

![The queue on a phone](../frontend/public/help/queue.png)

### Review: check the CV Apta wrote

Tap a card to open it. On a phone the screen has four tabs:

- **Job**: the posting. Words your CV covers are marked green, words it doesn't are marked red.
- **Bullets**: the CV's summary and the bullet points chosen and rewritten for this job. Tap **Evidence** to see, under each bullet, the line of your own CV it came from.
- **Cover letter**: a short letter for this job.
- **PDF**: a preview of the CV as it will look.

**Edit** changes the text yourself. In Edit, **Remove role** leaves a job out, and **+ Add role from your CV** brings back one Apta left out, with your CV's bullet points for it. **Regenerate** asks Apta to write it again, with an instruction if you like ("shorter summary", "lead with the data work").

**Added from your experience** (under the job title) lists words from the posting that your CV doesn't say but clearly shows, such as "SQL" when your CV describes PostgreSQL work. Hold or tap one to see why it was added and which lines of your CV show it. If one isn't true for you, remove it in Edit under **Added keywords**. Apta never adds a tool, language or certificate your CV doesn't name; those stay under "Missing from your CV".

**Edit job** (on the Job side) fixes the posting itself: its title, company, location or text, for example when a job came from an alert email with only a snippet. The CV already written isn't changed; Apta then says the job was edited and offers **Regenerate**.

Regenerate can also write the CV and cover letter in **French**: pick it under **Language**. Section headings and dates switch to French too; names of tools, employers and job titles stay as your CV writes them. An instruction can't add facts: a job or a language that isn't in your master CV is left out, so add it there first (spoken languages go under **Languages** in the CV form).

![Reviewing the bullets, with their evidence](../frontend/public/help/review.png)

### Approve and send the PDF

When it's right, tap **Approve**. Apta makes the PDF, and the CV is locked so what you sent can't change. To change it after all, tap **Reopen to edit**: Apta makes a new editable copy and the job goes back to review, so you can edit the CV or the job and approve again for a new PDF. The approved one stays in the revision list, and an application you already recorded keeps the PDF you sent. If you send the new one instead, tap **Sent r2 instead?** on the application bar and the application takes the new PDF. On the **PDF** tab:

- **Open PDF** shows it in your phone's PDF viewer.
- **Share** sends the file straight to WhatsApp, email, Google Drive or another app (on phones that support it).
- **Download** saves it.

Then apply on the employer's site with it, as you normally would.

![The approved PDF](../frontend/public/help/pdf.png)

### Record that you applied

Back in Apta, tap **Record application** on the job. Say where you applied (company site, LinkedIn…) and, if you like, when to follow up. Apta keeps a copy of the exact PDF you sent.

![Recording an application](../frontend/public/help/record.png)

### Follow up

**Applications** in the top bar lists everything you applied to. Under **Filters**, **follow-ups due** shows the ones whose follow-up date has come. Tap one to open it, then:

- tap its new status when you hear back (see section 6);
- **Undo** takes back the last change;
- write **Notes** (who you spoke to, what's next); they save when you tap elsewhere;
- set or change the **Follow up on** date.

![An application](../frontend/public/help/application.png)

## 4. What the scores mean

Each job can show two numbers, both out of 100. Neither is a promise: they help you decide what to read first.

- **pre** (pre-filter score) is worked out when the job is fetched, before any AI is used. It adds up how well the job fits your search: skills from your CV found in the posting, the job title, the level, how recent it is, and whether it's remote. Settings → Search preferences sets how much each part counts. Jobs below the threshold there are put aside as rejected: the **Ingestion** page lists the last day's, with the reason, and **Restore** brings one back if the filter got it wrong.
- **match** is given after tailoring. It's the AI's estimate of how much of the posting's core requirements your CV covers. Low means the job asks for things your CV doesn't show; that's worth knowing before you spend time on it.

## 5. What to check before approving

Apta only uses what's in your CV, and it checks itself, but you are the one sending it. Before tapping **Approve**:

1. **Read every bullet.** Is it true, and would you be happy to talk about it in an interview?
2. **Look for warnings** at the top of the draft. "Fact warnings" are claims Apta couldn't trace to your CV, such as a number or a tool that isn't there for that role. Fix or remove them. If you approve with fact warnings, Apta asks you to confirm.
3. **Tap Evidence** if a bullet surprises you: it shows the line of your CV it came from.
4. **Check the numbers**: years, percentages, team sizes. They must match your CV.
5. **Read the cover letter** out loud. It can overstate things ("led a team", "high-traffic") in ways no check catches.
6. **Check the employer's name** and the job title, in the CV and the letter.
7. **Look at the PDF** tab: one or two pages, nothing cut off.

If it's wrong in many places, **Regenerate** with an instruction is quicker than editing.

## 6. Statuses

**Jobs** (in the Queue):

| Status | Meaning |
| --- | --- |
| queued | Fetched, not tailored yet. |
| analyzing | Apta is writing the CV. |
| in review | Ready for you to check. |
| approved | You approved it; the PDF is ready. |
| rejected | You or the pre-filter set it aside. Restore brings it back. |
| failed | Something went wrong; the job says what. Tailor again to retry. |

**Applications** (in Applications):

| Status | Meaning |
| --- | --- |
| applied | You sent it. |
| interviewing | They got back to you: a call, a test or an interview. |
| offer | You got an offer. |
| rejected | They said no. |
| withdrawn | You pulled out. |

An application moves forward from applied to interviewing to offer, and can end as rejected or withdrawn at any point. Moving it to rejected or withdrawn clears its follow-up date. Each change is dated, and **Undo** takes back the last one.

## 7. Privacy: what Apta stores, and deleting it

Apta stores, for your account only:

- your Google email address and name, and when you last signed in;
- your CV, every version you saved;
- your search preferences and settings;
- the jobs found for you, the CVs and letters written for them, and the PDFs you approved;
- your applications: where and when you applied, the PDF you sent, your notes and follow-up dates;
- if you connected a mailbox for job alerts, its address and password (encrypted).

Other people using Apta can't see any of it. The admin runs the server, so they can technically reach the data, as with any service.

Where it goes:

- **The server** is in the United States (Amazon Web Services, N. Virginia), and the connection to it is encrypted (HTTPS).
- **Groq**, the AI service Apta uses, gets the job posting and your CV **without your name, email, phone or links** each time a CV is written. Reading an uploaded CV the first time sends the whole file's text.
- **Google** only tells Apta your email address and name when you sign in.
- **Backups** of everything are made every night and kept for 30 days, encrypted, in a private Amazon storage bucket.

Apta sets one cookie, to keep you signed in. There are no ads, trackers or analytics.

**To delete everything,** ask the admin to delete your account. That removes your account and all of the above, PDFs included, at once; copies in the backups disappear within 30 days. It can't be undone, so download any PDFs you want to keep first.
