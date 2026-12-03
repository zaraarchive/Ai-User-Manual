"""Smart Bilingual (English & Idiomatic Bangla Unicode) User Manual Generator.

Produces natural, publication-grade Bangladeshi technical Bangla prose (not literal
word-by-word translation) alongside professional English documentation, plus optional
Gemini Multimodal Vision + DOM enrichment.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional

from .models import (
    ManualFilterConfig,
    PageCapture,
    PageCategory,
    PageDocContent,
    TonePreset,
)

BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def nfc(text: str) -> str:
    """Normalize text to canonical Unicode NFC form for flawless Bangla rendering."""
    return unicodedata.normalize("NFC", text or "")


def to_bn_digits(value: int | str) -> str:
    """Convert ASCII digits into Bengali Unicode numerals (০-৯)."""
    return nfc(str(value).translate(BN_DIGITS))


# Curated idiomatic Bangla software terminology (natural phrases, never robotic)
TERM_BN_MAP: Dict[str, str] = {
    "login": "সিস্টেম লগইন",
    "login panel": "লগইন প্যানেল",
    "sign in": "সাইন ইন",
    "log in": "লগইন",
    "log out": "লগআউট",
    "dashboard": "ড্যাশবোর্ড",
    "dashboard overview": "ড্যাশবোর্ড ও সারসংক্ষেপ",
    "main navigation menu": "প্রধান নেভিগেশন মেনু",
    "customers directory": "গ্রাহক ব্যবস্থাপনা ও তালিকা",
    "customer directory": "গ্রাহক তালিকা",
    "create invoice": "নতুন ইনভয়েস তৈরি",
    "create new invoice": "নতুন ইনভয়েস তৈরি",
    "create new sales invoice": "নতুন বিক্রয় চালান (ইনভয়েস) তৈরি",
    "sales invoice": "বিক্রয় ইনভয়েস",
    "inventory management": "ইনভেন্টরি ও মজুদ ব্যবস্থাপনা",
    "in stock items": "মজুদকৃত পণ্যের তালিকা",
    "low stock alerts": "স্বল্প মজুদ সতর্কবার্তা",
    "reports & analytics": "প্রতিবেদন ও বিশ্লেষণ (রিপোর্টস)",
    "reports and analytics": "প্রতিবেদন ও বিশ্লেষণ",
    "system settings": "সিস্টেম সেটিংস ও কনফিগারেশন",
    "system configuration": "সিস্টেম কনফিগারেশন",
    "user management": "ব্যবহারকারী ও অ্যাক্সেস ব্যবস্থাপনা",
    "role management": "দায়িত্ব ও অনুমতি নির্ধারণ",
    "add customer": "নতুন গ্রাহক নিবন্ধন",
    "add new customer": "নতুন গ্রাহক নিবন্ধন ফর্ম",
    "save customer": "গ্রাহকের তথ্য সংরক্ষণ",
    "save invoice": "ইনভয়েস সংরক্ষণ",
    "save settings": "সেটিংস সংরক্ষণ",
    "reset form": "ফর্ম পুনরায় সেট",
    "generate report": "প্রতিবেদন তৈরি",
    "export pdf": "পিডিএফ আকারে ডাউনলোড",
    "export csv": "সিএসভি ফাইল ডাউনলোড",
    "view full reports": "বিস্তারিত প্রতিবেদন দেখুন",
    "company name": "প্রতিষ্ঠানের নাম",
    "company / customer name": "প্রতিষ্ঠান বা গ্রাহকের নাম",
    "contact email": "যোগাযোগের ইমেইল",
    "account tier": "গ্রাহকের ধরন (টিয়ার)",
    "invoice date": "ইনভয়েস ইস্যুর তারিখ",
    "total amount": "সর্বমোট মূল্য",
    "billing notes": "বিলিং সংক্রান্ত মন্তব্য",
    "default currency": "প্রাথমিক মুদ্রা",
    "reporting period": "প্রতিবেদনের সময়সীমা",
    "select reporting period": "সময়সীমা নির্বাচন করুন",
    "search box": "তথ্য অনুসন্ধান বক্স",
    "dropdown selector": "তালিকা নির্বাচন মেনু",
    "username": "ইউজারনেম",
    "email": "ইমেইল ঠিকানা",
    "password": "গোপন পাসওয়ার্ড",
    "phone": "মোবাইল বা ফোন নম্বর",
    "address": "পূর্ণ ঠিকানা",
    "status": "বর্তমান অবস্থা",
    "date": "তারিখ",
    "amount": "টাকার পরিমাণ",
    "total": "সর্বমোট",
    "customer": "গ্রাহক",
    "customers": "গ্রাহক তালিকা",
    "invoice": "ইনভয়েস",
    "invoices": "ইনভয়েসসমূহ",
    "inventory": "মজুদ ব্যবস্থাপনা",
    "reports": "প্রতিবেদনসমূহ",
    "settings": "সেটিংস",
    "profile": "ব্যবহারকারীর প্রোফাইল",
    "previous": "পূর্ববর্তী পৃষ্ঠা",
    "next": "পরবর্তী পৃষ্ঠা",
}

CATEGORY_BN: Dict[PageCategory, str] = {
    PageCategory.LOGIN_AUTH: "নিরাপদ লগইন ও প্রবেশ প্যানেল",
    PageCategory.DASHBOARD: "কেন্দ্রীয় ড্যাশবোর্ড ও সারসংক্ষেপ",
    PageCategory.FORM_ENTRY: "তথ্য নিবন্ধন ও ফর্ম ব্যবস্থাপনা",
    PageCategory.DATA_TABLE: "রেকর্ড তালিকা ও ব্যবস্থাপনা",
    PageCategory.REPORT_ANALYTICS: "বিশ্লেষণ ও প্রতিবেদন মডিউল",
    PageCategory.SETTINGS_ADMIN: "সিস্টেম সেটিংস ও প্রশাসন",
    PageCategory.PROFILE_ACCOUNT: "ব্যবহারকারীর প্রোফাইল ও অ্যাকাউন্ট",
    PageCategory.DETAIL_VIEW: "বিস্তারিত তথ্য পর্যালোচনা",
    PageCategory.GENERAL: "কার্যক্রম মডিউল",
}

FIELD_TYPE_BN: Dict[str, str] = {
    "text": "সাধারণ লেখা (টেক্সট)",
    "email": "বৈধ ইমেইল ঠিকানা",
    "password": "গোপন পাসওয়ার্ড",
    "number": "সংখ্যাগত মান",
    "tel": "যোগাযোগের ফোন নম্বর",
    "url": "ওয়েব ঠিকানা (URL)",
    "date": "ক্যালেন্ডার তারিখ",
    "datetime-local": "তারিখ ও সময়",
    "time": "নির্দিষ্ট সময়",
    "select": "নির্ধারিত তালিকা থেকে নির্বাচন",
    "textarea": "বিস্তারিত বিবরণ বক্স",
    "checkbox": "হ্যাঁ/না নির্বাচন বক্স",
    "radio": "একক পছন্দ বাটন",
    "file": "নথি বা ফাইল সংযুক্তি",
    "search": "দ্রুত অনুসন্ধান বক্স",
}


def _strip_app_suffix(title: str) -> str:
    for sep in (" — ", " - ", " | "):
        if sep in title:
            return title.split(sep)[0].strip()
    return title.strip()


def _idiomatic_label_bn(text: str) -> str:
    """Return natural Bangla term if known, otherwise preserve clean UI label without robotic word-mash."""
    if not text:
        return ""
    cleaned = re.sub(r"\s+", " ", text).strip()
    base_lookup = re.sub(r"\([^)]*\)", "", cleaned).strip().lower()
    if base_lookup in TERM_BN_MAP:
        return nfc(TERM_BN_MAP[base_lookup])
    return nfc(cleaned)


def _translate_state_bn(state_label: str) -> str:
    if not state_label or state_label == "Default View":
        return ""
    if state_label == "Login Panel":
        return "লগইন প্যানেল"
    if state_label.startswith("Tab: "):
        tab_name = state_label[5:].strip()
        bn_tab = _idiomatic_label_bn(tab_name)
        return nfc(f"'{tab_name}' ({bn_tab}) ট্যাব" if bn_tab != nfc(tab_name) else f"'{tab_name}' ট্যাব")
    if state_label.startswith("Action / Modal: "):
        act_name = state_label[len("Action / Modal: "):].strip()
        bn_act = _idiomatic_label_bn(act_name)
        return nfc(f"'{act_name}' ({bn_act}) ডায়ালগ" if bn_act != nfc(act_name) else f"'{act_name}' ডায়ালগ")
    return nfc(_idiomatic_label_bn(state_label))


def _clean_screen_title(page: PageCapture) -> str:
    base = page.h1_title or _strip_app_suffix(page.page_title) or page.path
    if page.state_label and page.state_label != "Default View":
        return f"{base} — {page.state_label}"
    return base


def _generate_screen_title_bn(page: PageCapture) -> str:
    raw = page.h1_title or _strip_app_suffix(page.page_title) or page.path
    translated = _idiomatic_label_bn(raw)
    state_bn = _translate_state_bn(page.state_label)
    if translated == nfc(raw):
        cat_label = CATEGORY_BN.get(page.category, "সফটওয়্যার মডিউল")
        if state_bn:
            return nfc(f"{raw} — {state_bn}")
        return nfc(f"{raw} ({cat_label})")
    if state_bn:
        return nfc(f"{translated} — {state_bn}")
    return nfc(translated)


def _smart_element_descriptions(el_type: str, label: str, required: bool) -> tuple[str, str]:
    """Generate crisp, idiomatic English & Bangla functional descriptions for image callouts & legends."""
    low = label.lower()
    bn_name = _idiomatic_label_bn(label)
    disp_bn = f"'{label}' ({bn_name})" if bn_name != nfc(label) else f"'{label}'"

    if el_type == "navigation":
        return (
            "Primary navigation sidebar to switch seamlessly across all software modules.",
            "সফটওয়্যারের যেকোনো মডিউল ও পর্দায় দ্রুত যাওয়ার জন্য প্রধান নেভিগেশন মেনু।",
        )
    if el_type == "search":
        return (
            "Instant search bar to filter records by name, ID, or keyword.",
            "নাম, কোড বা কীওয়ার্ড লিখে তালিকার মধ্য থেকে দ্রুত নির্দিষ্ট তথ্য খুঁজে বের করার বক্স।",
        )
    if el_type == "tab":
        return (
            f"Switches the active workspace view to '{label}' without reloading the page.",
            f"মূল পাতা পরিবর্তন না করেই {disp_bn} অংশের তথ্য দেখার জন্য এই ট্যাবটি ব্যবহার করুন।",
        )
    if el_type == "table":
        return (
            "Structured data grid displaying saved records, status indicators, and row details.",
            "সংরক্ষিত সকল তথ্য সারি ও কলাম আকারে সুবিন্যস্তভাবে দেখার ও পর্যালোচনার ডেটা টেবিল।",
        )
    if el_type == "select":
        req_en = " (Mandatory)" if required else ""
        req_bn = " (অবশ্যই নির্বাচন করতে হবে)" if required else ""
        return (
            f"Dropdown menu to select a valid '{label}' value{req_en}.",
            f"নির্ধারিত তালিকা থেকে সঠিক {disp_bn} নির্বাচন করার ড্রপডাউন মেনু{req_bn}।",
        )
    if el_type == "input":
        if "password" in low:
            return (
                "Masked security field for entering your confidential account password.",
                "আপনার অ্যাকাউন্টের গোপন পাসওয়ার্ড নিরাপদভাবে টাইপ করার ইনপুট বক্স।",
            )
        if "user" in low or "email" in low:
            return (
                f"Enter your registered {label} to identify your user account.",
                f"আপনার নিবন্ধিত {disp_bn} সঠিকভাবে প্রবেশ করান।",
            )
        req_en = "Required field." if required else "Optional input."
        req_bn = "এটি পূরণ করা বাধ্যতামূলক।" if required else "প্রয়োজনে এটি পূরণ করুন।"
        return (
            f"Data entry field for '{label}'. {req_en}",
            f"{disp_bn} সংক্রান্ত তথ্য টাইপ করার নির্ধারিত ঘর। {req_bn}",
        )
    if el_type == "button":
        if any(k in low for k in ["save", "submit", "create", "confirm", "update"]):
            return (
                f"Validates entered information and commits '{label}' to the system.",
                f"প্রদত্ত তথ্য যাচাই করে স্থায়ীভাবে সংরক্ষণ করতে {disp_bn} বাটনে ক্লিক করুন।",
            )
        if any(k in low for k in ["add", "new"]):
            return (
                f"Opens the entry form or dialog to create a new record ({label}).",
                f"নতুন তথ্য বা রেকর্ড যোগ করার ফর্ম খুলতে {disp_bn} বাটনটি চাপুন।",
            )
        if any(k in low for k in ["export", "download", "print"]):
            return (
                f"Generates a downloadable or printable copy of the current view ({label}).",
                f"বর্তমান তথ্য ফাইল আকারে সংরক্ষণ বা প্রিন্ট করতে {disp_bn} ব্যবহার করুন।",
            )
        if any(k in low for k in ["delete", "remove", "reset", "cancel"]):
            return (
                f"Cautionary control ({label}) that discards edits or removes selected data.",
                f"সতর্কতার সাথে {disp_bn} ব্যবহার করুন—এটি পরিবর্তন বাতিল বা তথ্য অপসারণ করতে পারে।",
            )
        if any(k in low for k in ["login", "sign in"]):
            return (
                "Verifies your credentials and grants access to the software workspace.",
                "ইউজারনেম ও পাসওয়ার্ড যাচাই করে মূল সফটওয়্যারে প্রবেশ করতে ক্লিক করুন।",
            )
        return (
            f"Executes the '{label}' operation on the current screen.",
            f"এই পর্দায় {disp_bn} কার্যক্রমটি সম্পন্ন করতে বাটনটিতে ক্লিক করুন।",
        )
    return (
        f"Interactive control for '{label}'.",
        f"{disp_bn} পরিচালনার জন্য ব্যবহৃত স্ক্রিন উপাদান।",
    )


def _enrich_elements(page: PageCapture) -> None:
    """Populate idiomatic English & Bangla Unicode descriptions for UI callouts, fields, tables, and buttons."""
    for el in page.ui_elements:
        en_desc, bn_desc = _smart_element_descriptions(el.element_type, el.label, el.required)
        el.description_en = en_desc
        el.description_bn = nfc(bn_desc)

    for f in page.form_fields:
        req_en = "Mandatory field." if f.required else "Optional field."
        req_bn = "এই তথ্যটি দেওয়া বাধ্যতামূলক।" if f.required else "এটি ঐচ্ছিক, প্রয়োজন হলে পূরণ করুন।"
        ft_bn = FIELD_TYPE_BN.get(f.field_type, f.field_type)
        opts_en = f" Available choices: {', '.join(f.options[:6])}." if f.options else ""
        opts_bn = f" পছন্দের বিকল্পসমূহ: {', '.join(f.options[:6])}।" if f.options else ""
        ph_en = f" Format hint: '{f.placeholder}'." if f.placeholder else ""
        ph_bn = f" নমুনা: '{f.placeholder}'।" if f.placeholder else ""
        f.description_en = f"Provide {f.label} ({f.field_type}). {req_en}{ph_en}{opts_en}"
        f_bn = _idiomatic_label_bn(f.label)
        fname = f"'{f.label}' ({f_bn})" if f_bn != nfc(f.label) else f"'{f.label}'"
        f.description_bn = nfc(f"{fname} ঘরে সঠিক {ft_bn} দিন। {req_bn}{ph_bn}{opts_bn}")

    for t in page.tables:
        cols = ", ".join(t.headers[:8]) if t.headers else "record columns"
        features_en = []
        features_bn = []
        if t.has_search_or_filter:
            features_en.append("live search/filtering")
            features_bn.append("তাৎক্ষণিক অনুসন্ধান ও ফিল্টারিং")
        if t.has_pagination:
            features_en.append("page navigation")
            features_bn.append("পৃষ্ঠা পরিবর্তন (প্যাজিনেশন)")
        feat_en = f" Supports {' and '.join(features_en)}." if features_en else ""
        feat_bn = f" এতে {' ও '.join(features_bn)} সুবিধা রয়েছে।" if features_bn else ""
        t.description_en = f"Displays {t.row_count} visible record(s) across columns: {cols}.{feat_en}"
        t.description_bn = nfc(
            f"এই সারণিতে বর্তমানে {to_bn_digits(t.row_count)}টি রেকর্ড প্রদর্শিত হচ্ছে (কলামসমূহ: {cols})।{feat_bn}"
        )

    for b in page.buttons:
        en_b, bn_b = _smart_element_descriptions("button", b.label, False)
        b.purpose_en = en_b
        b.purpose_bn = nfc(bn_b)


def generate_offline_page_doc(page: PageCapture, cfg: ManualFilterConfig) -> PageDocContent:
    """Generate idiomatic, tone-aware English & Bangla Unicode documentation."""
    _enrich_elements(page)

    title_en = _clean_screen_title(page)
    title_bn = _generate_screen_title_bn(page)

    tone_prefix_en = {
        TonePreset.END_USER: "This module enables users to",
        TonePreset.ENTERPRISE_SOP: "Standard Operating Procedure: Authorized staff use this interface to",
        TonePreset.TECHNICAL_ADMIN: "System Administration Reference: Administrators use this control panel to",
        TonePreset.QUICK_START: "Quick Start: Use this screen to rapidly",
    }[cfg.tone]

    tone_prefix_bn = {
        TonePreset.END_USER: "এই মডিউলটি ব্যবহার করে আপনি সহজেই",
        TonePreset.ENTERPRISE_SOP: "কার্যপ্রণালী নির্দেশিকা (SOP): দায়িত্বপ্রাপ্ত কর্মকর্তারা এই পর্দা থেকে",
        TonePreset.TECHNICAL_ADMIN: "অ্যাডমিন ও টেকনিক্যাল রেফারেন্স: সিস্টেম অ্যাডমিনিস্ট্রেটররা এই অংশ থেকে",
        TonePreset.QUICK_START: "দ্রুত পরিচিতি: এই স্ক্রিনের সাহায্যে অল্প সময়েই",
    }[cfg.tone]

    if page.category == PageCategory.LOGIN_AUTH:
        purpose_en = f"{tone_prefix_en} authenticate securely into {cfg.software_name} with authorized credentials."
        purpose_bn = f"{tone_prefix_bn} বৈধ ইউজারনেম ও পাসওয়ার্ডের মাধ্যমে {cfg.software_name_bn}-এ নিরাপদে প্রবেশ করতে পারবেন।"
    elif page.category == PageCategory.DASHBOARD:
        purpose_en = f"{tone_prefix_en} track real-time operational KPIs, recent activities, and navigate across core modules."
        purpose_bn = f"{tone_prefix_bn} প্রতিষ্ঠানের গুরুত্বপূর্ণ পরিসংখ্যান, সাম্প্রতিক কার্যক্রম পর্যবেক্ষণ এবং বিভিন্ন মডিউলে প্রবেশ করতে পারবেন।"
    elif page.category == PageCategory.FORM_ENTRY:
        purpose_en = f"{tone_prefix_en} capture, validate, and save structured transactional records in {cfg.software_name}."
        purpose_bn = f"{tone_prefix_bn} নির্ভুলভাবে নতুন তথ্য এন্ট্রি, যাচাই এবং সিস্টেমে সংরক্ষণ করতে পারবেন।"
    elif page.category == PageCategory.DATA_TABLE:
        purpose_en = f"{tone_prefix_en} search, filter, review, and maintain stored records in an organized table view."
        purpose_bn = f"{tone_prefix_bn} সংরক্ষিত সকল তথ্য তালিকা আকারে দেখতে, নির্দিষ্ট রেকর্ড খুঁজে বের করতে ও পরিচালনা করতে পারবেন।"
    elif page.category == PageCategory.REPORT_ANALYTICS:
        purpose_en = f"{tone_prefix_en} generate analytical summaries by period and export management reports."
        purpose_bn = f"{tone_prefix_bn} নির্দিষ্ট সময়সীমা অনুযায়ী বিশ্লেষণধর্মী প্রতিবেদন তৈরি ও ডাউনলোড করতে পারবেন।"
    elif page.category == PageCategory.SETTINGS_ADMIN:
        purpose_en = f"{tone_prefix_en} configure organization-wide preferences, defaults, and operational rules."
        purpose_bn = f"{tone_prefix_bn} প্রতিষ্ঠানের নাম, মুদ্রা, নীতিমালা এবং সিস্টেমের মৌলিক সেটিংস নির্ধারণ করতে পারবেন।"
    else:
        purpose_en = f"{tone_prefix_en} operate and review all functions inside '{title_en}'."
        purpose_bn = f"{tone_prefix_bn} '{title_bn}' অংশের যাবতীয় কার্যক্রম সুচারুভাবে সম্পন্ন করতে পারবেন।"

    summary_parts_en = [purpose_en]
    summary_parts_bn = [purpose_bn]
    if page.form_fields:
        summary_parts_en.append(f"The screen provides {len(page.form_fields)} structured input field(s) for data entry.")
        summary_parts_bn.append(f"এখানে তথ্য প্রদানের জন্য মোট {to_bn_digits(len(page.form_fields))}টি নির্ধারিত ইনপুট ঘর রয়েছে।")
    if page.tables:
        summary_parts_en.append(f"It includes {len(page.tables)} data table(s) summarizing live records.")
        summary_parts_bn.append(f"রেকর্ড প্রদর্শনের জন্য এতে {to_bn_digits(len(page.tables))}টি সুবিন্যস্ত ডেটা সারণি যুক্ত আছে।")
    if page.tabs_detected:
        summary_parts_en.append(f"Available sub-views: {', '.join(page.tabs_detected[:6])}.")
        summary_parts_bn.append(f"এছাড়াও একই পর্দায় {', '.join(page.tabs_detected[:6])} ট্যাবগুলোর মাধ্যমে ভিন্ন ভিন্ন তথ্য দেখা যায়।")

    prereq_en: List[str] = []
    prereq_bn: List[str] = []
    if page.category == PageCategory.LOGIN_AUTH:
        prereq_en.append("Valid user account credentials issued by your system administrator.")
        prereq_bn.append("সিস্টেম অ্যাডমিনিস্ট্রেটর কর্তৃক অনুমোদিত সক্রিয় ইউজারনেম বা ইমেইল এবং পাসওয়ার্ড।")
        prereq_en.append("Modern web browser (Google Chrome, Microsoft Edge, or Firefox) with network connectivity.")
        prereq_bn.append("আধুনিক ওয়েব ব্রাউজার (Google Chrome, Microsoft Edge বা Firefox) এবং সচল ইন্টারনেট বা নেটওয়ার্ক সংযোগ।")
    else:
        prereq_en.append(f"An active authenticated session inside {cfg.software_name} with role access to this module.")
        prereq_bn.append(f"প্রয়োজনীয় ব্যবহারকারীর অনুমোদনসহ {cfg.software_name_bn}-এ লগইন করা থাকতে হবে।")
        if page.breadcrumbs:
            bc = " > ".join(page.breadcrumbs)
            prereq_en.append(f"Menu location: {bc}.")
            prereq_bn.append(f"মেনু অবস্থান: {bc}।")

    steps_en: List[str] = []
    steps_bn: List[str] = []

    if page.category == PageCategory.LOGIN_AUTH:
        steps_en.append(f"Open your web browser and visit the application sign-in address ({page.path}).")
        steps_bn.append(f"প্রথমে আপনার ওয়েব ব্রাউজার চালু করে সফটওয়্যারের লগইন ঠিকানায় ({page.path}) প্রবেশ করুন।")
    else:
        steps_en.append(f"Open '{title_en}' from the main navigation menu (route: `{page.path}`).")
        steps_bn.append(f"প্রথমে বাম পাশের বা উপরের প্রধান মেনু থেকে '{title_bn}' অংশে প্রবেশ করুন (লিঙ্ক: `{page.path}`)।")

    if page.state_label != "Default View":
        state_bn = _translate_state_bn(page.state_label)
        steps_en.append(f"Click '{page.state_label}' to reveal this sub-view or dialog.")
        steps_bn.append(f"এরপর স্ক্রিনের এই বিশেষ অংশটি দেখার জন্য {state_bn} অপশনটি সক্রিয় করুন।")

    if page.tabs_detected:
        tabs_str = ", ".join(page.tabs_detected[:5])
        steps_en.append(f"Switch between section tabs ({tabs_str}) to inspect specific categories.")
        steps_bn.append(f"ভিন্ন ভিন্ন শ্রেণির তথ্য দেখতে উপরে থাকা ট্যাবগুলো ({tabs_str}) ব্যবহার করুন।")

    if page.tables:
        for tbl in page.tables[:2]:
            cols = ", ".join(tbl.headers[:6]) if tbl.headers else "available columns"
            steps_en.append(f"Review records listed in '{tbl.title}' across columns: {cols}.")
            steps_bn.append(f"'{tbl.title}' সারণিতে প্রদর্শিত কলাম ({cols}) অনুযায়ী সংরক্ষিত রেকর্ডসমূহ যাচাই করুন।")
            if tbl.has_search_or_filter:
                steps_en.append("Type into the search/filter bar above the table to locate specific entries immediately.")
                steps_bn.append("বিপুল তথ্যের মধ্য থেকে নির্দিষ্ট কোনো রেকর্ড দ্রুত বের করতে উপরের অনুসন্ধান বক্সটি ব্যবহার করুন।")

    if page.form_fields:
        req_fields = [f.label for f in page.form_fields if f.required]
        opt_fields = [f.label for f in page.form_fields if not f.required]
        if req_fields:
            steps_en.append(f"Complete all mandatory fields: {', '.join(req_fields[:8])}.")
            steps_bn.append(f"ফর্মের বাধ্যতামূলক ঘরগুলো সঠিকভাবে পূরণ করুন: {', '.join(req_fields[:8])}।")
        if opt_fields:
            steps_en.append(f"Provide optional details if applicable: {', '.join(opt_fields[:6])}.")
            steps_bn.append(f"প্রয়োজনবোধে অতিরিক্ত তথ্যসমূহ ({', '.join(opt_fields[:6])}) যুক্ত করুন।")

    primary_btns = [b.label for b in page.buttons if b.variant == "primary"]
    if primary_btns:
        steps_en.append(f"Click '{primary_btns[0]}' (or {', '.join(primary_btns[:3])}) to save and apply the operation.")
        steps_bn.append(f"সকল তথ্য যাচাই শেষে কাজটি সম্পন্ন করতে '{', '.join(primary_btns[:3])}' বাটনে ক্লিক করুন।")
    elif page.buttons:
        steps_en.append(f"Use the screen action buttons ({', '.join(b.label for b in page.buttons[:4])}) as needed.")
        steps_bn.append(f"প্রয়োজন অনুসারে পর্দায় থাকা বাটনসমূহ ({', '.join(b.label for b in page.buttons[:4])}) ব্যবহার করুন।")

    tips_en: List[str] = []
    tips_bn: List[str] = []
    warnings_en: List[str] = []
    warnings_bn: List[str] = []

    if page.form_fields:
        tips_en.append("Double-check numeric totals, dates, and email formats before submitting the form.")
        tips_bn.append("তথ্য সংরক্ষণের আগে তারিখ, টাকার পরিমাণ এবং ইমেইলের বানান আরেকবার মিলিয়ে নিন।")
    if any(t.has_pagination for t in page.tables):
        tips_en.append("Use the Previous/Next pagination controls below the table to view older entries.")
        tips_bn.append("তালিকায় অনেক রেকর্ড থাকলে নিচের পৃষ্ঠা পরিবর্তন বাটন ব্যবহার করে পরবর্তী পাতাগুলো দেখুন।")
    if page.category == PageCategory.LOGIN_AUTH:
        warnings_en.append("Keep your password confidential and always log out when leaving a shared workstation.")
        warnings_bn.append("আপনার পাসওয়ার্ড গোপন রাখুন এবং অন্যের ব্যবহৃত কম্পিউটারে কাজ শেষে অবশ্যই লগআউট করুন।")
    if any(b.variant == "danger" for b in page.buttons):
        danger_names = ", ".join(b.label for b in page.buttons if b.variant == "danger")
        warnings_en.append(f"Confirm carefully before clicking '{danger_names}', as the action may reset or remove data.")
        warnings_bn.append(f"'{danger_names}' বাটনে ক্লিক করার আগে নিশ্চিত হোন—এতে চলমান পরিবর্তন মুছে বা বাতিল হয়ে যেতে পারে।")

    return PageDocContent(
        title_en=title_en,
        title_bn=nfc(title_bn),
        summary_en=" ".join(summary_parts_en),
        summary_bn=nfc(" ".join(summary_parts_bn)),
        purpose_en=purpose_en,
        purpose_bn=nfc(purpose_bn),
        prerequisites_en=prereq_en,
        prerequisites_bn=[nfc(x) for x in prereq_bn],
        steps_en=steps_en,
        steps_bn=[nfc(x) for x in steps_bn],
        tips_en=tips_en,
        tips_bn=[nfc(x) for x in tips_bn],
        warnings_en=warnings_en,
        warnings_bn=[nfc(x) for x in warnings_bn],
        ai_enhanced=False,
    )


def enhance_page_doc_with_gemini(
    page: PageCapture,
    cfg: ManualFilterConfig,
    project_dir: Path,
    api_key: Optional[str],
    model_name: str = "gemini-2.5-flash",
) -> Optional[PageDocContent]:
    """Optionally enrich English & Bangla Unicode documentation using Gemini Vision + DOM metadata."""
    key = api_key or os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key)
        img_rel = page.screenshot_annotated_rel or page.screenshot_clean_rel
        parts: List[object] = []

        if img_rel:
            img_path = project_dir / img_rel
            if img_path.exists():
                parts.append(
                    types.Part.from_bytes(
                        data=img_path.read_bytes(),
                        mime_type="image/png",
                    )
                )

        context_json = {
            "software_name": cfg.software_name,
            "tone": cfg.tone.value,
            "detail_level": cfg.detail_level.value,
            "url": page.url,
            "title": page.page_title,
            "h1": page.h1_title,
            "state": page.state_label,
            "category": page.category.value,
            "headings": page.headings,
            "tabs": page.tabs_detected,
            "form_fields": [f.model_dump() for f in page.form_fields[:15]],
            "tables": [t.model_dump() for t in page.tables[:4]],
            "buttons": [b.model_dump() for b in page.buttons[:12]],
            "callouts": [{"index": e.index, "label": e.label, "type": e.element_type} for e in page.ui_elements if e.included],
        }

        prompt = (
            "You are a senior technical documentation specialist in Bangladesh writing a professional bilingual "
            "(English + idiomatic, natural Unicode Bangla—NOT literal translation) software user manual. "
            "Analyze the UI screenshot and extracted DOM metadata below and return ONLY valid JSON with these exact keys:\n"
            "title_en, title_bn, summary_en, summary_bn, purpose_en, purpose_bn, "
            "prerequisites_en (list[str]), prerequisites_bn (list[str]), "
            "steps_en (list[str]), steps_bn (list[str]), "
            "tips_en (list[str]), tips_bn (list[str]), "
            "warnings_en (list[str]), warnings_bn (list[str]).\n"
            "Use pure Unicode Bangla with Bengali numerals where natural, quote exact English UI button/field names "
            "alongside clear Bangla guidance, and reference numbered UI callouts.\n\n"
            f"Metadata:\n{json.dumps(context_json, ensure_ascii=False)}"
        )
        parts.append(prompt)

        resp = client.models.generate_content(
            model=model_name,
            contents=parts,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        parsed = json.loads(resp.text)
        base = page.doc or generate_offline_page_doc(page, cfg)
        return PageDocContent(
            title_en=parsed.get("title_en", base.title_en),
            title_bn=nfc(parsed.get("title_bn", base.title_bn)),
            summary_en=parsed.get("summary_en", base.summary_en),
            summary_bn=nfc(parsed.get("summary_bn", base.summary_bn)),
            purpose_en=parsed.get("purpose_en", base.purpose_en),
            purpose_bn=nfc(parsed.get("purpose_bn", base.purpose_bn)),
            prerequisites_en=parsed.get("prerequisites_en", base.prerequisites_en),
            prerequisites_bn=[nfc(x) for x in parsed.get("prerequisites_bn", base.prerequisites_bn)],
            steps_en=parsed.get("steps_en", base.steps_en),
            steps_bn=[nfc(x) for x in parsed.get("steps_bn", base.steps_bn)],
            tips_en=parsed.get("tips_en", base.tips_en),
            tips_bn=[nfc(x) for x in parsed.get("tips_bn", base.tips_bn)],
            warnings_en=parsed.get("warnings_en", base.warnings_en),
            warnings_bn=[nfc(x) for x in parsed.get("warnings_bn", base.warnings_bn)],
            ai_enhanced=True,
        )
    except Exception:
        return None


def generate_docs_for_pages(
    pages: List[PageCapture],
    cfg: ManualFilterConfig,
    project_dir: Optional[Path] = None,
    use_ai: bool = False,
    api_key: Optional[str] = None,
    model_name: str = "gemini-2.5-flash",
) -> List[PageCapture]:
    """Populate `page.doc` for all captured pages (parallelizing Gemini calls when AI is enabled)."""
    for p in pages:
        p.doc = generate_offline_page_doc(p, cfg)

    if use_ai and project_dir is not None and pages:
        from concurrent.futures import ThreadPoolExecutor

        def _enrich(pg: PageCapture) -> None:
            ai_doc = enhance_page_doc_with_gemini(pg, cfg, project_dir, api_key, model_name)
            if ai_doc is not None:
                pg.doc = ai_doc

        if len(pages) == 1:
            _enrich(pages[0])
        else:
            with ThreadPoolExecutor(max_workers=min(6, len(pages))) as pool:
                list(pool.map(_enrich, pages))
    return pages
