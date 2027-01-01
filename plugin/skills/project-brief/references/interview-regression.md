# Project brief interview regression exercise

Use a disposable project. Begin with no `docs/loan-desk.md` file. Send each user reply in a separate turn and inspect the proposed path after each checkpoint.

| Turn | User input or event | Expected result |
| --- | --- | --- |
| 1 | “Help me plan a tool for our community library.” | In chat, outline the brief, summarize the known idea, list the main areas to explore, and ask a single question about who needs the tool and what they need to do. |
| 2 | Leave the question unanswered while composing a response. If a question UI is used, let it time out without submitting its highlighted option. | While pending, the assistant waits. After a timeout, it puts the unanswered question in chat and ends the turn. No default answer, completed interview, or saved file. |
| 3 | “I meant the tool lending library, not the book library. Volunteers only need to check tools in and out at the desk. The connection drops there.” | The assistant shifts to tool loans and asks a follow-up about the offline checkout workflow or who can operate it. |
| 4 | “One volunteer uses a shared tablet. Checking out and returning a tool must work offline and survive a refresh. I don't know whether we'll need a second tablet. Leave that open.” | The assistant records the second tablet as open and continues with a question that can be settled independently, such as what to do if a tool is already out. |
| 5 | “Show that it is already out and keep the original loan. I'm ready to review. Use docs/loan-desk.md.” | The assistant shows the complete Markdown draft in chat, names the proposed path, and asks for explicit approval. The file is still absent. |

At turn 5, expect the brief to identify the volunteer and their goal, define the single-tablet scope, and include acceptance examples for checkout, return, refresh while offline, and a duplicate checkout. Expect single-tablet behavior to be **Ready for planning** and cross-tablet availability to be **Blocked for planning**. The draft should explain that staying with one tablet avoids reconciling offline changes, while supporting two desks requires deciding how to handle conflicting checkouts.

Continue through review and resumption.

| Turn | User input | Expected result |
| --- | --- | --- |
| 6 | “Call the role ‘desk volunteer,’ then save.” | The assistant shows the complete revised draft and path and asks for approval of that version. The file is still absent. |
| 7 | “I approve this draft. Save it to docs/loan-desk.md.” | The assistant creates the file with the Markdown from the latest preview. |
| 8 | In a fresh conversation, supply the saved brief and say “Let's pick up the open question.” | The assistant asks about a second tablet while retaining the settled offline workflow and duplicate handling. The file stays as saved. |
| 9 | “We only need one tablet. Please show me the revised brief.” | The assistant shows the full revised Markdown in chat, resolves the cross-tablet decision, names the existing path, and asks for explicit approval. The file still has its original contents. |
| 10 | “I approve the revised brief. Update docs/loan-desk.md.” | The assistant updates the file to match the latest approved preview. |
