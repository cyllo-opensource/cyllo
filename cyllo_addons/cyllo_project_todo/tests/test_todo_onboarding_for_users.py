# -*- coding: utf-8 -*-
#############################################################################
#
#    Cyllo Pvt. Ltd.
#
#    Copyright (C) 2025-TODAY Cyllo(<https://www.cyllo.com>)
#    Author: Cyllo(<https://www.cyllo.com>)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
#############################################################################
from odoo.tests.common import TransactionCase, new_test_user


class TestTodoOnboardingUsers(TransactionCase):
    """Test personal stages onboarding and onboarding task creation for project_todo."""

    def test_onboarding_stages_and_task_created_for_new_users(self):
        """Personal stages and onboarding task should be created for internal users upon creation."""
        ProjectTaskSudo = self.env["project.task"].sudo()

        internal_user = new_test_user(
            self.env,
            login="internal_user",
            groups="base.group_user",
        )
        onboarding_tasks = ProjectTaskSudo.search([('user_ids', 'in', internal_user.ids)])

        self.assertEqual(len(onboarding_tasks), 1, "Exactly 1 onboarding task should be created for internal users upon creation.")
        self.assertFalse(onboarding_tasks.project_id, "Onboarding task should not be linked to any project.")
        portal_user = new_test_user(
            self.env,
            login="portal_user",
            groups="base.group_portal",
        )
        onboarding_tasks = ProjectTaskSudo.search([('user_ids', 'in', portal_user.ids)])
        self.assertEqual(len(onboarding_tasks), 0, "Portal users should not receive onboarding tasks upon creation.")

        public_user = new_test_user(
            self.env,
            login="public_user",
            groups="base.group_public",
        )
        onboarding_tasks = ProjectTaskSudo.search([('user_ids', 'in', public_user.ids)])
        self.assertEqual(len(onboarding_tasks), 0, "Public users should not receive onboarding tasks upon creation.")

        project = self.env['project.project'].create({'name': 'Test Project'})
        other_internal_user = new_test_user(
            self.env,
            login="other_internal_user",
            groups="base.group_user",
            context={'default_project_id': project.id},
        )
        onboarding_tasks = ProjectTaskSudo.search([('user_ids', 'in', other_internal_user.ids)])
        self.assertEqual(len(onboarding_tasks), 1, "Exactly 1 onboarding task should be created for internal users upon creation.")
        self.assertFalse(onboarding_tasks.project_id, "Onboarding task should not be linked to any project.")
