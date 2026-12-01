"""Short tool descriptions (v1.2).

Every tool description is sent to the client in ``tools/list``; long
docstrings made that response large. The docstrings in the code stay as
developer documentation; the client only sees these one-liners.
"""

from __future__ import annotations

from typing import Any

SHORT: dict[str, str] = {
    # courses
    "get_courses": "List your courses with their teachers.",
    # results
    "get_results": "Your grades, newest first. course_filter = part of a course name; include_details adds feedback.",
    "get_periods": "School-year periods (terms) with dates and which one is active.",
    "get_reports": "Report cards (rapporten) with date, class and school year.",
    # planner / agenda
    "get_schedule": "Lessons of one day. date_offset: 0 today, 1 tomorrow, -1 yesterday.",
    "get_week_schedule": "Timetable of a whole week (Mon-Sun). week_offset: 0 this week, 1 next.",
    "get_future_tasks": "Upcoming assignments and tasks by date and course (agenda, or planner when the agenda is empty).",
    "get_planned_elements": "Planner items for the next days_ahead days: tasks, tests, events, days off. types filters, include_details adds descriptions.",
    "get_planned_element_details": "One planner item in full: description, attachments and links.",
    "download_planned_attachment": "Download a planner item's attachment (text, image or file, plus a 1-hour link).",
    "get_upcoming_tests": "Tests and exams in the next N days, with the study material (description).",
    "get_homework": "Assignments and to-dos due in the next N days.",
    "get_exam_schedule": "Exam schedule: exam periods and every test/exam per day in the next N days.",
    # messages
    "get_messages": "List messages (box_type INBOX/SENT/DRAFT/SCHEDULED/TRASH), with search_query, sender_filter, include_body.",
    "get_message": "Read one message in full (sender, receivers, text, attachments). Marks it read.",
    "get_unread_count": "Number of unread inbox messages and who sent them.",
    "get_attachments": "List a message's attachments (name, size, file_id).",
    "download_attachment": "Download a message attachment (text, image or file, plus a 1-hour link).",
    "mark_messages_read": "Mark messages as read.",
    "send_message": (
        "Send a message. to/cc/bcc: names, 'user:<id>:<ss>' codes or 'klas:3B'. "
        "attachments: {name, text|content_base64|file_token}. ALWAYS get the user's OK on the draft first."
    ),
    "reply_to_message": "Reply to a message (reply_all for everyone). ALWAYS get the user's OK on the text first.",
    # documents
    "get_course_documents": "Browse a course's Documenten, one folder at a time (no course = list courses).",
    "search_documents": "Search document names in the Documenten of all courses (or one course).",
    "read_course_document": "Read a course document as text (PDF, Word, PowerPoint, Excel...).",
    "download_course_document": "Download a course document (text, image or file, plus a 1-hour link).",
    "get_learning_paths": "List a course's leerpaden (learning paths).",
    "get_learning_path": "Sections and steps of one leerpad, with progress (read-only).",
    # school / account
    "get_homepage_blocks": "Homepage 'in de kijker' blocks (e.g. monthly menu, calendar, announcements).",
    "download_homepage_image": "Download an image from a homepage block so you can see it.",
    "get_student_support_links": "The school's student support links.",
    "get_student_notes": "Student file notes (LVS dossierlijnen), newest first; confidential notes are hidden.",
    "get_student_absences": "Recorded absences (LVS), newest first; since = YYYY-MM-DD.",
    "get_children": "Children linked to a parent login (Mijn kinderen).",
    "switch_child": "Switch the session to another linked child (birth_date dd-mm-yyyy if that school asks).",
}


def apply(server: Any) -> int:
    """Give every registered tool its short description; returns how many changed."""
    changed = 0
    for tool in server._tool_manager.list_tools():
        short = SHORT.get(tool.name)
        if short and tool.description != short:
            tool.description = short
            changed += 1
    return changed
