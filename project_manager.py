"""In-memory project registry backed by JSON storage."""
import dataclasses
import logging

from models import Project
from utils import safe_regex_list, normalize_usernames

logger = logging.getLogger(__name__)


class ProjectManager:
    def __init__(self, storage):
        self.storage = storage
        self.data = self.storage.load_projects()
        self.projects = self._load_projects()

    def _load_projects(self):
        out = {}
        for item in self.data.get("projects", []):
            try:
                # Ignore unknown keys instead of crashing on schema drift.
                known_fields = {f.name for f in dataclasses.fields(Project)}
                clean = {k: v for k, v in item.items() if k in known_fields}
                p = Project(**clean)
            except TypeError as exc:
                logger.error("Skipping malformed project entry %r: %s", item, exc)
                continue
            out[p.name.lower()] = p
        return out

    def reload(self):
        self.data = self.storage.load_projects()
        self.projects = self._load_projects()

    def save(self):
        self.data["projects"] = [dataclasses.asdict(p) for p in self.projects.values()]
        self.storage.save_projects(self.data)

    def list_projects(self):
        return list(self.projects.values())

    def get(self, name):
        return self.projects.get((name or "").lower())

    def add_project(self, project: Project):
        self.projects[project.name.lower()] = project
        self.save()

    def remove_project(self, name):
        if not self.get(name):
            return False
        del self.projects[name.lower()]
        self.save()
        return True

    def toggle(self, name, enabled):
        p = self.get(name)
        if not p:
            return False
        p.enabled = enabled
        self.save()
        return True

    def add_regex(self, name, regex):
        p = self.get(name)
        if not p:
            return False
        if regex not in p.regexes:
            p.regexes.append(regex)
            self.save()
        return True

    def remove_regex(self, name, regex):
        p = self.get(name)
        if not p:
            return False
        if regex in p.regexes:
            p.regexes.remove(regex)
            self.save()
        return True

    def set_chat_ids(self, name, chat_ids):
        """Replace the Telegram chat IDs that receive alerts for this project."""
        p = self.get(name)
        if not p:
            return False
        p.chat_ids = list(dict.fromkeys(str(x).strip() for x in chat_ids if str(x).strip()))
        self.save()
        return True

    def add_users(self, name, users):
        """Add tracked Twitter/X usernames to a project.

        NOTE: this used to (incorrectly) write into `chat_ids`, which is the
        Telegram notification list — that meant /addusers, /removeusers and
        /importusers silently corrupted where alerts were sent instead of
        adding tracked accounts. Usernames now live in their own field.
        """
        p = self.get(name)
        if not p:
            return False
        p.usernames = normalize_usernames(list(p.usernames) + list(users))
        self.save()
        return True

    def remove_users(self, name, users):
        p = self.get(name)
        if not p:
            return False
        remove_set = {u.strip().lstrip("@").lower() for u in users if u.strip()}
        p.usernames = [u for u in p.usernames if u.lower() not in remove_set]
        self.save()
        return True

    def compiled_regexes(self, project_name):
        p = self.get(project_name)
        return safe_regex_list(p.regexes) if p else []
