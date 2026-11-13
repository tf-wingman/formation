"""Human workspace mutations: explicit attribution, optimistic edits and revisions."""
from wingman_tasks.application.tasks import Conflict, Store


class Workspace(Store):
    @staticmethod
    def changes(request, nullable=()):
        changes = request.model_dump(exclude={'expected_version', 'actor'}, exclude_unset=True)
        if not changes:
            raise Conflict('No changes supplied')
        if any(value is None and key not in nullable for key, value in changes.items()):
            raise Conflict('A required field cannot be empty')
        return changes

    def update_project(self, identifier, request):
        with self.locked():
            value = self.read('projects', identifier)
            self.version(value, request.expected_version)
            changes = self.changes(request)
            value.update(changes)
            self.event(value, 'human', 'edited', changes)
            self.write('projects', value)
            return value

    def update_human_task(self, identifier, request):
        with self.locked():
            value = self.read('tasks', identifier)
            self.version(value, request.expected_version)
            changes = self.changes(request, {'assignee', 'reviewer', 'due_date', 'parent_id'})
            candidate = {**value, **changes}
            if candidate.get('reviewer'):
                if candidate['reviewer'] == candidate['assignee']:
                    raise Conflict('Assignee and reviewer must be different agents')
                if candidate['reviewer'].split('@')[0] not in {'ProductMaster', 'TechMaster', 'Worker', 'CorporateFixer', 'Seeker', 'Hunter'}:
                    raise Conflict('Reviewer must name a supported agent role and host')
            dependencies = candidate['depends_on']
            if len(dependencies) != len(set(dependencies)):
                raise Conflict('Duplicate dependencies')
            related_ids = dependencies + ([candidate['parent_id']] if candidate.get('parent_id') else [])
            for related_id in related_ids:
                if related_id == identifier:
                    raise Conflict('A task cannot depend on or parent itself')
                if self.read('tasks', related_id)['project_id'] != value['project_id']:
                    raise Conflict('Dependencies and parent must belong to the same project')
            # Reject transitive dependency and parent cycles, including future edits.
            def reaches(start, field):
                pending, seen = [start], set()
                while pending:
                    current = pending.pop()
                    if current == identifier:
                        return True
                    if current in seen:
                        continue
                    seen.add(current)
                    record = self.read('tasks', current)
                    linked = record.get(field)
                    pending.extend(linked if isinstance(linked, list) else [linked] if linked else [])
                return False
            if any(reaches(dep, 'depends_on') for dep in dependencies):
                raise Conflict('Dependency cycle')
            if candidate.get('parent_id') and reaches(candidate['parent_id'], 'parent_id'):
                raise Conflict('Parent cycle')
            if any(c['met'] and not c['evidence'].strip() for c in candidate['done_criteria']):
                raise Conflict('Met criteria require evidence')
            if any(t['result'] != 'pending' and not t['evidence'].strip() for t in candidate['test_cases']):
                raise Conflict('Executed tests require evidence')
            if candidate['status'] == 'done':
                if not all(c['met'] and c['evidence'].strip() for c in candidate['done_criteria']) or not all(
                        t['result'] == 'passed' and t['evidence'].strip() for t in candidate['test_cases']):
                    raise Conflict('Complete the acceptance criteria and test evidence before moving to Done')
                if any(self.read('tasks', dep)['status'] != 'done' for dep in dependencies):
                    raise Conflict('Complete dependencies before moving to Done')
            execution_fields = {'title', 'description', 'role', 'assignee', 'reviewer', 'depends_on',
                                'parent_id', 'done_criteria', 'test_cases', 'status'}
            fenced = bool(value.get('lease') and execution_fields.intersection(changes))
            if fenced:
                candidate['lease_generation'] += 1
                candidate['lease'] = None
                if 'status' not in changes:
                    candidate['status'] = 'blocked'
                    changes['status'] = 'blocked'
            if candidate['status'] != 'in_progress':
                candidate['lease'] = None
            if candidate['status'] == 'review' and value['status'] != 'review':
                candidate['submitted_by'] = 'human'
            elif candidate['status'] == 'todo':
                candidate['submitted_by'] = None
            details = {**changes, 'lease_revoked': fenced}
            self.event(candidate, 'human', 'edited', details)
            self.write('tasks', candidate)
            return candidate

    def comment(self, identifier, request):
        with self.locked():
            value = self.read('tasks', identifier)
            self.version(value, request.expected_version)
            self.event(value, 'human', 'commented', {'body': request.body})
            self.write('tasks', value)
            return value

    def create_document(self, request, actor="human"):
        with self.locked():
            if self.exists('documents', request.id):
                raise Conflict('Document ID already exists')
            if request.project_id:
                self.read('projects', request.project_id)
            value = request.model_dump(exclude={'actor'})
            value.update(schema_version=1, version=0, created_by=actor, created_at=self.clock(),
                         history=[], archived=False)
            self.event(value, actor, 'created', {'title': value['title'], 'body': value['body'], 'archived': False})
            self.write('documents', value)
            return value

    def update_document(self, identifier, request, actor="human"):
        with self.locked():
            value = self.read('documents', identifier)
            self.version(value, request.expected_version)
            value.update(self.changes(request))
            self.event(value, actor, 'edited', {key: value[key] for key in ['title', 'body', 'archived']})
            self.write('documents', value)
            return value

    def snapshot(self):
        """One coherent, compact board snapshot; full evidence stays in detail reads."""
        with self.locked():
            result = {}
            fields = {
                'projects': ['id', 'name', 'objective', 'repository_url', 'default_branch', 'archived', 'version', 'updated_at'],
                'tasks': ['id', 'project_id', 'title', 'description', 'status', 'assignee', 'role', 'reviewer',
                          'priority', 'labels', 'due_date', 'depends_on', 'parent_id', 'version', 'updated_at'],
                'documents': ['id', 'project_id', 'title', 'body', 'archived', 'version', 'updated_at'],
            }
            for kind, keys in fields.items():
                result[kind] = [{key: value.get(key) for key in keys} for identifier in self.identifiers(kind)
                                for value in [self.read(kind, identifier)]]
            return result
