# SEO Blog Posting Automation

This application manages the full monthly SEO blog workflow: client sync, keyword proposals (created automatically by the Claude scheduler), human approval, blog generation, review, and publishing to Blogger, Dev.to, Tumblr, and Substack.

Menu options in `run.bat`:

1. Sync clients
2. Generate complete blogs with Groq
3. Publish approved blogs to selected sites
4. Refresh monthly sheet layout only
5. Exit

Topic proposals are no longer a menu option. They are created by the Claude scheduler (see "2. Topic proposals").

Keep `.env`, the `credentials` folder, and all account keys private. Do not share or upload them.

## First-time setup

1. Double-click `install.bat`.
2. Place your Google OAuth desktop credentials file at `credentials/credentials.json`.
3. Open `.env` and fill in the required values.
4. Double-click `run.bat`.

`install.bat` creates the virtual environment, installs required packages, creates required folders, and checks that Google Chrome is available for Substack sign-in.

If Google Chrome is installed in a non-standard location, set `SUBSTACK_CHROME_EXECUTABLE` in `.env` to the full path of `chrome.exe`.

## What to configure in `.env`

Fill the following values before using the related part of the application:

| Area | Required configuration |
| --- | --- |
| Google and Sheets | `GOOGLE_CREDENTIALS_FILE`, `MASTER_SHEET_ID`, `MASTER_SHEET_TAB`, and `BLOGGER_DOCS_ROOT_FOLDER_ID` |
| Client and keyword sync | `SE_RANKING_API_KEY` |
| Blog generation | `GROQ_API_KEY` |
| Dev.to | `DEVTO_API_KEY` when you use Dev.to |
| Tumblr | The four `TUMBLR_...` values when you use Tumblr |
| Substack | Set `SUBSTACK_PUBLICATION_SUBDOMAIN` to your publication name, for example `yourpublication` for `yourpublication.substack.com` |

Keep the default Substack values unless you have a specific reason to change them:

```text
SUBSTACK_AUTH_MODE=dedicated_chrome
SUBSTACK_CDP_URL=http://127.0.0.1:9222
SUBSTACK_CHROME_PROFILE_PATH=substack_auth/chrome_profile
```

## Complete monthly workflow

Run `run.bat`, then follow this order.

### 1. Sync clients

Choose **1. Sync clients** when starting a new month, when a client is added, or when client access/details have changed.

This refreshes the client list and creates or updates the required client workflow sheets.

### 2. Topic proposals (automatic, Claude scheduler)

You do not run anything for this step. The Claude routine **SE-rank-blog-topic-gen** (claude.ai/code/routines) runs at 9:00 AM IST on the 10th, the 20th and the last day of every month.

For every client whose `workingStatus` is `TRUE` in the master sheet it:

1. Reads keyword rankings from SE Ranking (the tracked project; if the project has no tracked keywords it uses the domain's ranking keywords instead).
2. Sorts keywords into segments (top 10 small gain, outside top 10 big gain, big drop, potential but flat) and picks up to 4 keywords.
3. Writes 3 different topic proposals per keyword (up to 12 per client per run) and appends them to the current month's tab. If the tab does not exist it is created with the standard headers and the `yes`/`no` and `publishSite` dropdowns.
4. Fills only `Service / Practice Area`, `Blog Topic`, `Explanation`, `Primary Keyword`, `Secondary Keywords`, `Service` and `Country`. `ApproveKeyword`, `ApprovedBlog` and `Posted` start as `no`, and `publishSite` starts as `none`.
5. Skips topics that already exist in any monthly tab of that client.
6. Writes `Claude Scheduler | Success | <time>` (or Failed with the reason) to `lastRun` / `lastError` in the master sheet.

To run it early, open the routine on claude.ai/code/routines and choose Run now (the date check applies unless it is switched to a manual run). The routine's rules are in [`TOPIC_SCHEDULER.md`](TOPIC_SCHEDULER.md).

### 3. Approve topics in the client sheet

Review the proposed topics in each client sheet. For every topic you want to turn into a blog, set `ApproveKeyword` to `yes`.

Leave it as `no` or `none` for topics you do not want to generate now.

### 4. Generate complete blogs

Choose **2. Generate complete blogs with Groq**.

Select the required clients. The application generates a Google Doc only for rows where `ApproveKeyword` is `yes` and no valid generated blog already exists.

Blogs are generated in three stages:

1. A plain-text article brief is created from the topic, keywords, target country, service, and the client's `ClientDetails` brand context.
2. A plain-text first article chunk is generated from that brief.
3. A final editor call assembles the complete article, adds the remaining sections, exactly five FAQs, a conclusion, and a CTA. This final call returns only a minimal JSON object containing `blog_markdown`; metadata is created locally after the article is received.

The normal article target is 800–1600 words, but word count is a soft target. A useful article is not rejected only because it is shorter or longer. Final checks still require one H1, a conclusion, exactly five unique FAQs, country relevance, keywords, and valid article structure. If a conclusion lacks a clear CTA, the application adds a conservative service CTA before validation.

If generation is interrupted, the application saves the brief and Part 1 and can reuse them on the next run instead of starting that row again from the beginning.

The Google Doc link is added automatically to `GeneratedBlog`.

### 5. Review and approve generated blogs

Open the Google Doc from `GeneratedBlog` and review it. When it is ready to post, set `ApprovedBlog` to `yes`.

Then select the destination in `publishSite`.

### 6. Publish or create drafts

Choose **3. Publish approved blogs to selected sites**.

The application first shows the exact ready-row count for every selected client and destination, for example:

```text
example.com: 4 rows -> Blogger 1 | Dev.to 1 | Tumblr 1 | Substack 1
Acme Foods: 1 rows -> Blogger 0 | Dev.to 0 | Tumblr 0 | Substack 1
Total: Blogger 1 | Dev.to 1 | Tumblr 1 | Substack 2
```

It then displays the currently configured publishing accounts. At that screen:

- Press `Y` to continue with the displayed accounts.
- Press `N` to return to the main menu.
- Press `1` to update Blogger.
- Press `2` to update Dev.to.
- Press `3` to update Tumblr.
- Press `4` to update the shared Substack account.

Next, choose one of these modes:

- **Create drafts**: creates or updates a draft at the selected destination. Review and publish it manually on that site.
- **Publish immediately**: posts publicly. You must type `Y` at the final confirmation before any live post is made.

### 7. Monthly sheet layout refresh

Choose **4. Refresh monthly sheet layout only** if you only need to refresh the approved monthly sheet layout and do not need to run client sync.

## Client sheet columns

| Column | Purpose |
| --- | --- |
| `Blog Topic` | The proposed or selected blog topic. |
| `Primary Keyword` / `Secondary Keywords` | Keyword information used for the topic and article. |
| `ApproveKeyword` | Set to `yes` to generate the topic as a complete blog. |
| `publishSite` | Choose `blogger`, `dev.to`, `tumblr`, `substack`, or `none`. |
| `GeneratedBlog` | Automatically receives the generated Google Doc link. |
| `ApprovedBlog` | Set to `yes` only after the generated blog is reviewed and ready to post. |
| `Posted` | Updated automatically to show draft or published status. Do not manually mark a row as posted. |
| `Published URL` | Automatically receives the draft/editor URL or verified live post URL. |
| `Last Status` / `Last Updated` | Automatically records the most recent result. |

## Client details and brand context

The master sheet includes a `ClientDetails` column. Store useful, verified information about the client there, such as its business description, services, audience, positioning, terminology, and preferred tone. This value is passed to all three blog-generation stages as brand context.

Leave `ClientDetails` blank when no verified context is available. The application then instructs Groq not to invent client claims, awards, clients, credentials, products, or other unsupported facts.

## Rules for a publish-ready row

A row is ready only when all of these are true:

1. `ApprovedBlog` is `yes`.
2. `publishSite` is Blogger, Dev.to, Tumblr, or Substack.
3. `GeneratedBlog` contains a valid Google Doc link.
4. The row is not already marked as fully posted.

## How posting is processed

Posts are handled one row at a time.

The application does not move to the next row until it has completed the current row and written that row’s posting result/link back to the client sheet. If a row fails, posting stops for that client so the error can be corrected safely.

Substack includes short request delays, a 20–60 second delay after each completed Substack post, and a 5-second delay before the first post of the next client after a completed client post. These delays reduce rapid requests; they do not resolve invalid settings, permission errors, or an unavailable Substack endpoint.

## Blogger account setup

The first time you publish to Blogger, choose the Google account and Blogger site when prompted. The application saves that Blogger site as the default for that client.

To change it later, choose option 3, select the client, and press `1` at the publishing-account screen.

## Dev.to account setup

1. Create or copy an API key from Dev.to account settings.
2. Choose option 3 and press `2` at the publishing-account screen.
3. Paste the API key when prompted.
4. Confirm that the displayed Dev.to username is correct.

The configured Dev.to account is used for selected Dev.to rows.

## Tumblr account setup

Before publishing to Tumblr, collect these values from your Tumblr application/account:

- Consumer key
- Consumer secret
- OAuth token
- OAuth token secret

Choose option 3 and press `3` at the publishing-account screen. Enter the four values and the Tumblr blog hostname for each selected client, for example `yourblog.tumblr.com`.

After a successful post, the verified Tumblr URL is added to the client sheet.

## Substack account setup and publishing

Substack uses one shared publication for all selected clients.

1. Set `SUBSTACK_PUBLICATION_SUBDOMAIN` in `.env`.
2. Set `publishSite` to `substack` for the required approved rows.
3. In option 3, press `4` to sign in or replace the shared Substack session.
4. A dedicated real Google Chrome window opens with a separate Substack-only profile.
5. Log in manually in that Chrome window. Complete every password, OTP, CAPTCHA, verification link, and security challenge yourself.
6. Return to the terminal only after login is successful, then press ENTER.
7. The application verifies the login and saves reusable authentication state.

You normally need to press ENTER only during first sign-in or when the saved session expires. You do not need to sign in again for every Substack post.

In draft mode, Substack creates and verifies a draft first, and the draft/editor URL is written to the sheet. In publish mode, it verifies the final published URL before updating the sheet.

If a run stops after a Substack draft is created, the application uses the saved draft state and content fingerprint to recover the same draft rather than create a duplicate post.

The dedicated Substack Chrome profile is stored in `substack_auth/chrome_profile`; saved authentication state is stored in `substack_auth/storage_state.json`. These files remain private and are excluded from Git. When the application exits, it closes only the dedicated Chrome window it opened for Substack. It does not close or change your normal Chrome browser/profile.

## If a blog does not generate

Generation now applies local cleanup before final validation. It adds missing target-country context, accepts common country aliases, inserts missing required keywords, and supplies a conservative conclusion CTA when the conclusion does not contain one. Exactly five unique FAQs are required. Missing FAQ answers are corrected by the model rather than invented locally.

The first two stages return plain text and do not use strict JSON schemas. Only the final assembly stage uses simple JSON mode, with one field: `blog_markdown`. This avoids failures caused by large nested or dynamic JSON schemas. Metadata and word count are created locally after the final article is received.

The final word-count target is 800–1600 words, but it is not the only acceptance condition and is not used as a failure reason by itself. Larger structural issues receive targeted final corrections, with up to three attempts. A Google Doc is created only after final validation succeeds.

If the log says `article brief saved` or `Part 1 saved`, those stages completed successfully. A later failure occurred during final assembly or validation. Retrying option 2 can reuse the saved stages automatically.

Temporary Google read/value-update errors wait 35 seconds before retrying, up to three times. A longer server-provided wait takes precedence. Creation and append requests are not blindly retried because an uncertain result could produce duplicates. Persistent outages or invalid content can still stop a row with an error.

Check the terminal message for the client, sheet row, and topic. Common checks:

1. Confirm `ApproveKeyword` is `yes`.
2. Confirm Groq settings in `.env` are filled correctly.
3. Retry option 2. Completed saved parts may be reused automatically.
4. If the message says validation failed, review the topic and retry after correcting the row if required.

If you see a token or JSON error, confirm that the startup log shows the current pipeline version and that you launched the `run.bat` from the project folder. The current workflow uses `text chunks + final json_object`; it should not report the old `blog_brief` JSON-schema error.

## If a blog does not publish

1. Confirm the row meets all publish-ready rules above.
2. Confirm the selected destination account is displayed correctly.
3. Read the exact client, sheet row, and error in the terminal.
4. Correct the account, permission, destination, or sheet setting identified by the error.
5. Run option 3 again. Drafts and recoverable Substack state are reused where possible.

Do not manually add a fake post URL or set `Posted` to `yes`; that prevents the application from safely retrying the row.

## Updating the application

When the application files are updated:

1. Close the running application.
2. Replace/update the project files.
3. Double-click `install.bat` again. It keeps the existing `.env` file and installs any new required packages.
4. Start again with `run.bat`.

## Running tests

For technical verification only:

```powershell
.venv\Scripts\python.exe -m pytest
```
