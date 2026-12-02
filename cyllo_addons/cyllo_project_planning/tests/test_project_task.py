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
from datetime import timedelta

import pytz

from odoo.tests.common import TransactionCase
from odoo import fields

class TestProjectTaskPlanAllocation(TransactionCase):
    """
    Test cases for project task allocation planning, covering count computation,
    view actions, and wizard initialization.
    """

    @classmethod
    def setUpClass(cls):
        """
        Setup class-level test data for project task allocation tests.
        """
        super().setUpClass()

        cls.Project = cls.env['project.project']
        cls.Task = cls.env['project.task']
        cls.Employee = cls.env['hr.employee']
        cls.User = cls.env['res.users']
        cls.PlanAllocation = cls.env['plan.allocation']
        cls.AllocationType = cls.env['allocation.type']

        cls.user = cls.User.create({
            'name': 'Test User',
            'login': 'test_user_alloc',
            'email': 'test_user_alloc@example.com',
        })

        cls.employee = cls.Employee.create({
            'name': 'Test Employee',
            'user_id': cls.user.id,
        })

        cls.allocation_type = cls.AllocationType.create({
            'name': 'Test Allocation Type',
        })

        cls.project = cls.Project.create({
            'name': 'Test Project',
            'allow_billable': False,
            'billing_type': 'not_billable'
        })

        cls.task = cls.Task.create({
            'name': 'Test Task',
            'project_id': cls.project.id,
            'user_ids': [(6, 0, [cls.user.id])],
            'date_assign': fields.Datetime.now(),
            'date_deadline': fields.Datetime.now(),
        })
        cls.slot_start, cls.slot_end = cls._working_slot()

    @classmethod
    def _working_slot(cls):
        """One hour inside the test employee's first working period next week,
        so allocations pass cyllo_planning's working-hours check whatever
        time, day or time zone the tests run in."""
        calendar = cls.employee.resource_calendar_id or cls.env.company.resource_calendar_id
        start = pytz.UTC.localize(fields.Datetime.now() + timedelta(days=7))
        intervals = calendar._work_intervals_batch(
            start, start + timedelta(days=7), resources=cls.employee.resource_id
        )[cls.employee.resource_id.id]
        begin, stop, _meta = next(iter(intervals))
        begin = begin.astimezone(pytz.UTC).replace(tzinfo=None)
        stop = stop.astimezone(pytz.UTC).replace(tzinfo=None)
        return begin, min(begin + timedelta(hours=1), stop)

    def test_allocation_count_compute(self):
        """
        Test the computation of the allocation count on the task.
        """
        self.PlanAllocation.create({
            'task_id': self.task.id,
            'employee_id': self.employee.id,
            'user_id': self.user.id,
            'allocation_type_id': self.allocation_type.id,
            'start_datetime': self.slot_start,
            'end_datetime': self.slot_end,
        })

        self.task.invalidate_recordset(['plan_allocation_ids'])

        self.assertEqual(
            self.task.allocation_count,
            1,
            "Allocation count should be 1 after creating allocation"
        )

    def test_action_view_allocations(self):
        """
        Test the action that opens the view for allocations related to the task.
        """
        action = self.task.action_view_allocations()

        self.assertEqual(action['res_model'], 'plan.allocation')
        self.assertEqual(action['view_mode'], 'tree')
        self.assertIn(('task_id', '=', self.task.id), action['domain'])

    def test_action_plan_task_allocations(self):
        """
        Test the action that opens the wizard to plan task allocations.
        """
        action = self.task.action_plan_task_allocations()
        context = action.get('context', {})

        self.assertEqual(action['res_model'], 'project.plan.allocation')
        self.assertEqual(action['target'], 'new')
        self.assertEqual(context.get('default_task_id'), self.task.id)
        self.assertEqual(context.get('default_project_id'), self.project.id)
        self.assertIn(self.employee.id, context.get('default_employee_ids'))

    def test_project_task_allocation_editability(self):
        """
        Test that project_id and task_id are editable and synchronize correctly.
        """
        # Create allocation with project only
        alloc = self.PlanAllocation.create({
            'project_id': self.project.id,
            'employee_id': self.employee.id,
            'user_id': self.user.id,
            'allocation_type_id': self.allocation_type.id,
            'start_datetime': self.slot_start,
            'end_datetime': self.slot_end,
        })
        self.assertEqual(alloc.project_id, self.project)
        self.assertFalse(alloc.task_id)

        # Set task_id and check that project_id gets updated
        alloc.task_id = self.task
        self.assertEqual(alloc.project_id, self.project)

        # Simulate changing project_id via onchange - should clear task_id if project differs
        new_project = self.Project.create({'name': 'Another Project'})
        alloc.project_id = new_project
        alloc._onchange_project_id()
        self.assertFalse(alloc.task_id)

    def test_wizard_creates_one_allocation_per_employee(self):
        """
        Planning a task from the wizard creates one allocation per selected
        employee, linked to the task and its project, and marks the task allocated.
        """
        second_employee = self.Employee.create({'name': 'Second Test Employee'})
        wizard = self.env['project.plan.allocation'].create({
            'task_id': self.task.id,
            'employee_ids': [(6, 0, [self.employee.id, second_employee.id])],
            'allocation_type_id': self.allocation_type.id,
            'start_datetime': self.slot_start,
            'end_datetime': self.slot_end,
        })
        wizard.action_plan_task_allocations()

        allocations = self.task.plan_allocation_ids
        self.assertEqual(allocations.employee_id, self.employee | second_employee)
        self.assertEqual(allocations.task_id, self.task)
        self.assertEqual(allocations.project_id, self.project)
        self.assertTrue(self.task.is_allocated)
        self.assertEqual(self.task.allocation_count, 2)

    def _plan_from_wizard(self, **values):
        """Run the planning wizard for the test task and employee."""
        self.env['project.plan.allocation'].create({
            'task_id': self.task.id,
            'employee_ids': [(6, 0, self.employee.ids)],
            'allocation_type_id': self.allocation_type.id,
            'start_datetime': self.slot_start,
            'end_datetime': self.slot_end,
            **values,
        }).action_plan_task_allocations()

    def test_task_no_longer_allocated_after_allocations_deleted(self):
        """
        Deleting a task's allocations clears its allocated state, so it can be
        planned again.
        """
        self._plan_from_wizard()
        self.assertTrue(self.task.is_allocated)
        self.task.plan_allocation_ids.unlink()
        self.assertFalse(self.task.is_allocated)
        self.assertEqual(self.task.allocation_count, 0)

    def test_allocation_count_per_task_when_read_together(self):
        """Reading several tasks at once gives each task its own allocation count."""
        unplanned_task = self.Task.create({'name': 'Unplanned Task', 'project_id': self.project.id})
        self._plan_from_wizard()
        tasks = self.task | unplanned_task
        tasks.invalidate_recordset(['allocation_count'])
        self.assertEqual(tasks.mapped('allocation_count'), [1, 0])

    def test_wizard_description_saved_on_allocations(self):
        """The description typed in the wizard is saved on the allocations."""
        self._plan_from_wizard(description='Install the new server rack')
        self.assertEqual(self.task.plan_allocation_ids.description, 'Install the new server rack')
