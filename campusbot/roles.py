"""Who can do what (v4: one bot, many colleges).

  owner    from ADMIN_IDS: everything, in every college; the only one who can add or remove trusted admins
  trusted  🛡 trusted admin (at most 3, added by the owner): manages every college, invites college admins and below
  dean     🎓 college admin (titled Dean, Principal…): whole college: upload for everyone, delete anything,
           invite HODs/teachers/CRs/students
  hod      one department: upload for the department, manage its files, invite teachers/CRs of the department
  teacher  one class: upload for the class, manage the class's files, invite CRs of the class
  cr       one class: upload for the class, delete only their own uploads

Combined classes: an HOD or class teacher names a group of classes (/combine cnlab = 3rd year CSE-A, 3rd year CYS-A).
Uploads and notices tagged #cnlab reach every class in it; staff of any class in it can post and manage.
"""

from __future__ import annotations

from dataclasses import dataclass

from .ids import Klass

ROLES = ("dean", "hod", "teacher", "cr")
RANK = {"owner": 0, "trusted": 0, "dean": 1, "hod": 2, "teacher": 3, "cr": 4}
TITLE = {"owner": "👑 Owner", "trusted": "🛡 Trusted admin", "dean": "🎓 Dean", "hod": "🏛 HOD",
         "teacher": "👩‍🏫 Class teacher", "cr": "🙋 CR"}
PLATFORM = ("owner", "trusted")  # every college
TOP = ("owner", "trusted", "dean")  # a whole college
MAX_TRUSTED = 3
ADMIN_TITLES = ("Dean", "Principal", "Director", "Admin")  # what a college admin is called (or their own words)


def ordinal(n: int) -> str:
    return f"{n}{'st' if n == 1 else 'nd' if n == 2 else 'rd' if n == 3 else 'th'}"


@dataclass(frozen=True)
class Role:
    name: str  # owner | trusted | dean | hod | teacher | cr
    dept: str = ""
    year: int = 0
    section: str = ""
    person: str = ""  # their name: "Rohit"
    label: str = ""  # a college admin's title: "Dean", "Principal"

    @property
    def job(self) -> str:
        """What they are, in words: 'Dean', 'CSE HOD', 'CSE-B 1st year class teacher', 'CSE-A 1st year CR'."""
        if self.name == "dean":
            return self.label or "College admin"
        if self.name in ("owner", "trusted"):
            return {"owner": "Owner", "trusted": "Trusted admin"}[self.name]
        if self.name == "hod":
            return f"{self.dept} HOD" if self.dept else "HOD"
        cls = f"{self.dept}-{self.section}" if self.section else self.dept
        yr = f" {ordinal(self.year)} year" if self.year else ""
        return f"{cls}{yr} {'class teacher' if self.name == 'teacher' else 'CR'}".strip()

    @property
    def display(self) -> str:
        """'Rohit (Dean)', 'Priya (CSE HOD)'; just the job when no name is known."""
        return f"{self.person} ({self.job})" if self.person else self.job

    @property
    def klass(self) -> Klass | None:
        return Klass(self.dept, self.year, self.section) if self.dept else None

    @property
    def scope_label(self) -> str:
        if self.name in TOP:
            return "whole college"
        k = self.klass
        if self.name == "hod" and k:
            return f"{k.dept} department"
        return k.label if k else "-"

    @property
    def title(self) -> str:
        emoji = TITLE[self.name].split(" ", 1)[0]
        if self.person or self.label:
            return f"{emoji} {self.display}"
        return f"{TITLE[self.name]}" + ("" if self.name in TOP else f" · {self.scope_label}")

    def audience(self) -> str:
        """Who an upload is for, by default."""
        if self.name in TOP or not self.dept:
            return ""
        if self.name == "hod" or not self.year:
            return f"dept:{self.dept}"
        return f"class:{self.dept}-{self.year}-{self.section}"


def needs_scope(role: str) -> str:
    """'' | 'dept' | 'class'"""
    return {"dean": "", "hod": "dept", "teacher": "class", "cr": "class"}.get(role, "")


INVITES = {  # who may invite whom (students always come in with a class, a department or the whole college)
    "owner": ("dean", "hod", "teacher", "cr", "student"),
    "trusted": ("dean", "hod", "teacher", "cr", "student"),
    "dean": ("hod", "teacher", "cr", "student"),
    "hod": ("teacher", "cr", "student"),
    "teacher": ("cr", "student"),
    "cr": ("student",),
}


def can_assign(actor: Role, role: str, target: Klass | None) -> bool:
    """May `actor` give `role` (with scope `target`) to someone? role 'student' = a student join link."""
    if role not in (*ROLES, "student") or role not in INVITES.get(actor.name, ()):
        return False
    if actor.name in TOP:
        return True
    if actor.name == "hod":
        return target is not None and target.dept == actor.dept
    same_class = target is not None and (target.dept, target.year, target.section) == \
        (actor.dept, actor.year, actor.section)
    if actor.name == "teacher":
        return same_class
    return actor.name == "cr" and same_class


def atoms(audience: str) -> list[str]:
    """'classes:CSE-3-A|CYS-3-A' (a combined class) -> ['class:CSE-3-A', 'class:CYS-3-A']; anything else -> [itself]."""
    if audience.startswith("classes:"):
        return [f"class:{k}" for k in audience[8:].split("|") if k]
    return [audience]


def combined(keys: list[str]) -> str:
    """Audience string for several classes (keys like 'CSE-3-A'); one class stays a plain class audience."""
    keys = list(dict.fromkeys(k for k in keys if k))
    return f"class:{keys[0]}" if len(keys) == 1 else "classes:" + "|".join(keys)


def parse_audience(audience: str) -> tuple[str, str, int, str]:
    """'' -> ('all','',0,''); 'dept:CSE' -> ('dept','CSE',0,''); 'class:CSE-3-B' -> ('class','CSE',3,'B')"""
    if not audience:
        return "all", "", 0, ""
    kind, _, rest = audience.partition(":")
    if kind == "dept":
        return "dept", rest, 0, ""
    parts = rest.split("-")
    dept = parts[0] if parts else ""
    year = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    sec = parts[2] if len(parts) > 2 else ""
    return "class", dept, year, sec


def audience_label(audience: str) -> str:
    parts = atoms(audience)
    if len(parts) > 1:
        labels = [audience_label(x) for x in parts]
        return " + ".join(labels) if len(labels) <= 3 else f"{len(labels)} combined classes"
    kind, dept, year, sec = parse_audience(audience)
    if kind == "all":
        return "everyone"
    if kind == "dept":
        return f"{dept} department"
    return Klass(dept, year, sec).label


def audience_tags(audience: str) -> list[str]:
    """Tags that make the existing branch/year/section ranking work for this audience."""
    if len(atoms(audience)) > 1:  # combined classes: only tag what they all share
        sets = [set(audience_tags(x)) for x in atoms(audience)]
        return sorted(set.intersection(*sets))
    kind, dept, year, sec = parse_audience(audience)
    tags = []
    if dept:
        tags.append(dept.lower())
    if year:
        tags.append(f"year{year}")
    if sec:
        tags.append(f"sec{sec.lower()}")
    return tags


def in_audience(audience: str, branch: str, year: int, section: str) -> bool:
    """Is a student (by profile) part of this audience? Students without a section still get class alerts."""
    if len(atoms(audience)) > 1:
        return any(in_audience(x, branch, year, section) for x in atoms(audience))
    kind, dept, ayear, asec = parse_audience(audience)
    if kind == "all":
        return True
    if not branch or branch.upper() != dept.upper():
        return False
    if kind == "dept":
        return True
    if ayear and year and ayear != year:
        return False
    if ayear and not year:
        return False
    return not (asec and section and asec.upper() != section.upper())


def can_post_to(actor: Role, audience: str) -> bool:
    """May `actor` upload/notice for this (combined) audience? Their own class must be part of it."""
    if actor.name in TOP:
        return True
    for x in atoms(audience):
        kind, dept, year, sec = parse_audience(x)
        if actor.name == "hod" and dept == actor.dept:
            return True
        if actor.name in ("teacher", "cr") and (dept, year, sec) == (actor.dept, actor.year, actor.section):
            return True
    return False


def can_manage(actor: Role, doc_audience: str, uploaded_by: int, actor_id: int) -> bool:
    """May `actor` rename/delete/re-categorise a file?"""
    if actor.name in TOP:
        return True
    if uploaded_by == actor_id:
        return True
    if len(atoms(doc_audience)) > 1:  # a combined class: HODs/teachers of any class in it can manage
        return any(can_manage(actor, x, uploaded_by, actor_id) for x in atoms(doc_audience))
    kind, dept, year, sec = parse_audience(doc_audience)
    if actor.name == "hod":
        return kind != "all" and dept == actor.dept
    if actor.name == "teacher":
        return kind == "class" and (dept, year, sec) == (actor.dept, actor.year, actor.section)
    return False
