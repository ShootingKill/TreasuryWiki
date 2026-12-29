Research and AI
===============

Connect Gemini or OpenAI
------------------------

1. Obtain an API key from Google AI Studio for Gemini or the OpenAI developer platform for OpenAI. Check the provider's current model IDs, pricing, limits and data-use terms.
2. Open a page and choose Library > AI chat (Ctrl+Shift+J). Choose the provider, enter a compatible chat model ID and paste the key into the API key field.
3. To test without sharing wiki content, uncheck every source and ask "What is a bibliography?" Review the request and confirm only if it contains what you intended.

Keys are temporary unless you select Save entered key in system keyring. On a confirmed request this replaces the saved key, even if the request fails. Leave the field blank to reuse a saved key. Manage saved entries in Windows Credential Manager under wiki.services. Never put a key in a page or chat message.

Summarize or ask about a page
-----------------------------

Highlight a passage in View or Edit and right-click > AI chat. Your selection starts checked. For a whole page or document, check the source by name. Full-page sources use saved text; select an unsaved passage directly to include it.

Leave the question blank for a summary, or ask a specific question such as "Which terms need a definition?" Review the provider, model, instructions, source names and content before sending.

Check the answer and its references. Approve and insert latest answer adds only the last reply. In View, it appends to the page in Markdown. In Edit, insertion replaces selected text or uses the cursor. Save the page when ready. If autosave is on, the edit can be saved automatically.

Protect chat privacy
--------------------

Follow-ups include previous questions and answers, even after a provider change. Unchecking a source excludes its original text from the next turn, but replies may still quote it. Clear chat before switching providers or starting an unrelated question.

Clear chat removes local history and unchecks the sources. Closing or inserting ends this conversation. Neither action recalls a request or deletes a provider's copy. Do not submit confidential material without permission.

Search scholarly sources
------------------------

1. Open Library > Research. Enter search terms, choose providers and set the number of results per provider (1 to 50, initially 10).
2. Choose Review search, check the terms and confirm. The search shares the terms and search parameters, not your files or library. Avoid sensitive terms because they appear in request URLs.
3. Select a result and choose Review and add selected result. Correct missing fields, choose Apply to working library, then Save library.

Crossref covers publisher metadata across disciplines. Europe PMC focuses on life sciences. Both start enabled and need no key. OpenAlex starts off and requires an API key in this app. Its key travels in the HTTPS query string. Avoid sharing request logs.

Each provider returns one page of results. Rate limits apply. If one fails, other results remain available. Matching DOI identifiers are grouped with provider names. Similar titles alone are not merged. Grouping is not verification.

Link a paper and insert a citation
----------------------------------

1. Open the destination page. Add a document with Library > Add to library or Attach files.
2. In Research, choose New record or select an existing record and choose Edit / link file. Pick the Local file and check the metadata.
3. Choose Apply to working library. Save library commits the changes; Cancel discards working changes. Linking a file does not upload it to a research provider.
4. To cite a record, select it in the local library, choose Preview citation, check the DOI or URL and choose Save library and insert citation. Review the page before saving.

A citation identifies a source. It does not verify an AI-generated claim.

Compare papers with AI
----------------------

In Research, Ctrl-click individual records or Shift-click a range. Choose Ask AI about results or Ask AI about library for the list you used.

Only the selected metadata starts checked. To compare full documents, enable Library > Text indexing, link each file to a library record and explicitly check the extracted text in AI chat. Metadata alone is not the paper.

Try "Compare the methods and identify evidence missing from these sources." Review exactly what will be sent. Cancel returns to Research. Save library and insert latest answer commits working library changes and adds the approved draft to the open page.

Troubleshoot AI and research
----------------------------

For a missing document, check that Browse files offers Open extracted text. Try Library > Rebuild search. Scanned PDFs require text extraction outside the wiki.

For a rejected request, check connectivity, the provider, exact model ID, API key, account quota and keyring access. Try a short question with fewer sources. The app does not automatically shorten requests or switch providers. Responses over 8 MB are rejected.

For a failed scholarly search, retry with one provider at a time. If AI is unavailable, local editing and manual research records still work.
