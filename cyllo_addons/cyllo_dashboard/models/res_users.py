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
import pytz
import logging

from datetime import timedelta

from odoo import api, fields, models, SUPERUSER_ID, _
from odoo.exceptions import AccessDenied,ValidationError, UserError
from odoo.http import request

_logger = logging.getLogger(__name__)

# put POSIX 'Etc/*' entries at the end to avoid confusing users - see bug 1086728

# Built once at import time instead of being rebuilt on every call/request.
_TZ_MAPPING = {
        "Africa/Asmera": "Africa/Nairobi",
        "America/Argentina/ComodRivadavia": "America/Argentina/Catamarca",
        "America/Buenos_Aires": "America/Argentina/Buenos_Aires",
        "America/Cordoba": "America/Argentina/Cordoba",
        "America/Fort_Wayne": "America/Indiana/Indianapolis",
        "America/Indianapolis": "America/Indiana/Indianapolis",
        "America/Jujuy": "America/Argentina/Jujuy",
        "America/Knox_IN": "America/Indiana/Knox",
        "America/Louisville": "America/Kentucky/Louisville",
        "America/Mendoza": "America/Argentina/Mendoza",
        "America/Rosario": "America/Argentina/Cordoba",
        "Antarctica/South_Pole": "Pacific/Auckland",
        "Asia/Ashkhabad": "Asia/Ashgabat",
        "Asia/Calcutta": "Asia/Kolkata",
        "Asia/Chungking": "Asia/Shanghai",
        "Asia/Dacca": "Asia/Dhaka",
        "Asia/Katmandu": "Asia/Kathmandu",
        "Asia/Macao": "Asia/Macau",
        "Asia/Rangoon": "Asia/Yangon",
        "Asia/Saigon": "Asia/Ho_Chi_Minh",
        "Asia/Thimbu": "Asia/Thimphu",
        "Asia/Ujung_Pandang": "Asia/Makassar",
        "Asia/Ulan_Bator": "Asia/Ulaanbaatar",
        "Atlantic/Faeroe": "Atlantic/Faroe",
        "Australia/ACT": "Australia/Sydney",
        "Australia/LHI": "Australia/Lord_Howe",
        "Australia/North": "Australia/Darwin",
        "Australia/NSW": "Australia/Sydney",
        "Australia/Queensland": "Australia/Brisbane",
        "Australia/South": "Australia/Adelaide",
        "Australia/Tasmania": "Australia/Hobart",
        "Australia/Victoria": "Australia/Melbourne",
        "Australia/West": "Australia/Perth",
        "Brazil/Acre": "America/Rio_Branco",
        "Brazil/DeNoronha": "America/Noronha",
        "Brazil/East": "America/Sao_Paulo",
        "Brazil/West": "America/Manaus",
        "Canada/Atlantic": "America/Halifax",
        "Canada/Central": "America/Winnipeg",
        "Canada/Eastern": "America/Toronto",
        "Canada/Mountain": "America/Edmonton",
        "Canada/Newfoundland": "America/St_Johns",
        "Canada/Pacific": "America/Vancouver",
        "Canada/Saskatchewan": "America/Regina",
        "Canada/Yukon": "America/Whitehorse",
        "Chile/Continental": "America/Santiago",
        "Chile/EasterIsland": "Pacific/Easter",
        "Cuba": "America/Havana",
        "Egypt": "Africa/Cairo",
        "Eire": "Europe/Dublin",
        "Europe/Kiev": "Europe/Kyiv",
        "Europe/Uzhgorod": "Europe/Kyiv",
        "Europe/Zaporozhye": "Europe/Kyiv",
        "GB": "Europe/London",
        "GB-Eire": "Europe/London",
        "GMT+0": "Etc/GMT",
        "GMT-0": "Etc/GMT",
        "GMT0": "Etc/GMT",
        "Greenwich": "Etc/GMT",
        "Hongkong": "Asia/Hong_Kong",
        "Iceland": "Africa/Abidjan",
        "Iran": "Asia/Tehran",
        "Israel": "Asia/Jerusalem",
        "Jamaica": "America/Jamaica",
        "Japan": "Asia/Tokyo",
        "Kwajalein": "Pacific/Kwajalein",
        "Libya": "Africa/Tripoli",
        "Mexico/BajaNorte": "America/Tijuana",
        "Mexico/BajaSur": "America/Mazatlan",
        "Mexico/General": "America/Mexico_City",
        "Navajo": "America/Denver",
        "NZ": "Pacific/Auckland",
        "NZ-CHAT": "Pacific/Chatham",
        "Pacific/Enderbury": "Pacific/Kanton",
        "Pacific/Ponape": "Pacific/Guadalcanal",
        "Pacific/Truk": "Pacific/Port_Moresby",
        "Poland": "Europe/Warsaw",
        "Portugal": "Europe/Lisbon",
        "PRC": "Asia/Shanghai",
        "ROC": "Asia/Taipei",
        "ROK": "Asia/Seoul",
        "Singapore": "Asia/Singapore",
        "Türkiye": "Europe/Istanbul",
        "UCT": "Etc/UTC",
        "Universal": "Etc/UTC",
        "US/Alaska": "America/Anchorage",
        "US/Aleutian": "America/Adak",
        "US/Arizona": "America/Phoenix",
        "US/Central": "America/Chicago",
        "US/Eastern": "America/New_York",
        "US/East-Indiana": "America/Indiana/Indianapolis",
        "US/Hawaii": "Pacific/Honolulu",
        "US/Indiana-Starke": "America/Indiana/Knox",
        "US/Michigan": "America/Detroit",
        "US/Mountain": "America/Denver",
        "US/Pacific": "America/Los_Angeles",
        "US/Samoa": "Pacific/Pago_Pago",
        "W-SU": "Europe/Moscow",
        "Zulu": "Etc/UTC",
    }


def _tz_mapping():
    return _TZ_MAPPING


# Computed lazily once and cached - the source data never changes at runtime.
_TZ_SELECTION = None


def _tz_get():
    """
        Get a list of timezones.
        :param self: Model instance.
        :return: list: List of timezones.
        """
    global _TZ_SELECTION
    if _TZ_SELECTION is None:
        # Start with all valid pytz timezones
        valid_timezones = set(pytz.all_timezones)
        filtered_timezones = valid_timezones - set(_TZ_MAPPING.keys())
        mapped_timezones = {new_tz for new_tz in _TZ_MAPPING.values() if
                            new_tz in valid_timezones}
        all_zones = filtered_timezones.union(mapped_timezones)
        _TZ_SELECTION = [(tz, tz) for tz in sorted(
            all_zones,
            key=lambda tz: tz if not tz.startswith('Etc/') else '_')]
    return _TZ_SELECTION


class ResUsers(models.Model):
    """
        Model for extending user details.
    """
    _inherit = 'res.users'

    banner_image = fields.Binary("Banner Image")
    quick_access_wallpaper = fields.Binary("Quick Access Wallpaper")
    quick_access_wallpaper_mime = fields.Char("Quick Access Wallpaper Mime")

    @classmethod
    def _login(cls, db, login, password, user_agent_env):
        if not password:
            raise AccessDenied()
        ip = request.httprequest.environ['REMOTE_ADDR'] if request else 'n/a'
        try:
            with cls.pool.cursor() as cr:
                self = api.Environment(cr, SUPERUSER_ID, {})[cls._name]
                with self._assert_can_auth(user=login):
                    user = self.search(self._get_login_domain(login), order=self._get_login_order(), limit=1)
                    if not user:
                        raise AccessDenied()
                    user = user.with_user(user)
                    user._check_credentials(password, user_agent_env)
                    tz = request.httprequest.cookies.get('tz') if request else None
                    tz = _tz_mapping().get(tz, tz)
                    if tz in pytz.all_timezones and (not user.tz or not user.login_date):
                        # first login or missing tz -> set tz to browser tz
                        user.tz = tz
                    user._update_last_login()
        except AccessDenied:
            _logger.info("Login failed for db:%s login:%s from %s", db, login, ip)
            raise

        _logger.info("Login successful for db:%s login:%s from %s", db, login, ip)

        return user.id

    idle_timer = fields.Boolean(help="Enable idle timer to set idle time")
    idle_time = fields.Integer(string="Idle Time (In minutes)", default=10,
                               help="Set idle time for user. You will be logged out from the session"
                                    " once the timer ends")
    api_key = fields.Char(help="API key from OpenWeatherMap")
    location_set = fields.Selection(
        selection=[('auto', 'Use Browser Location'),
                   ('manual', 'Manual Location')],
        string="Set Location", default='auto',
        help="Use Browser Location: Fetching data based on browsers location, Manual Location:Need to specify the city"
             " in the city field")
    city = fields.Char()

    # SQL constraints
    _sql_constraints = [
        ('positive_idle_time', 'CHECK(idle_time >= 1)',
         'Idle Time should be a greater than or equal to one minute.'),
    ]

    @api.model
    def _check_credentials(self, password, user_agent_env):
        """
            Check user credentials and log login details.
        """
        res = super(ResUsers, self)._check_credentials(password, user_agent_env)
        try:
            current_tz = _tz_mapping()[
                self.env.user.tz] if self.env.user.tz in _tz_mapping() else self.env.user.tz
            login_time = fields.Datetime.now().astimezone(
                pytz.timezone(current_tz))
            ip_address = user_agent_env.get('REMOTE_ADDR')
            vals = {
                'name': self.name,
                'ip_address': ip_address,
                'date_time': login_time,
                'res_user_id': self.id,
            }
            self.env['login.user.detail'].sudo().create(vals)
        except Exception:
            return res
        return res

    @api.model
    def get_current_user_details(self):
        """
         Retrieves details of currently logged-in users
        """
        current_user = self.env.user
        company = current_user.company_id
        return {
            'id': current_user.id,
            'name': current_user.name,
            'language': self.env['res.lang'].search(
                [('code', '=', current_user.lang)]).id,
            'active_lang': [
                {'id': lang.id, 'name': lang.name, 'code': lang.code}
                for lang in
                self.env['res.lang'].search([('active', '=', True)])],
            'work_email': current_user.email,
            'phone': current_user.partner_id.phone or current_user.partner_id.mobile or '',
            'company': company.name or '',
            'company_id': company.id,
            'has_company_logo': bool(company.logo),
            'job_position': current_user.employee_id.job_id.name
            if hasattr(current_user, 'employee_id') and current_user.employee_id else '',
            'timezone': _tz_get(),
            'current_tz': _tz_mapping()[
                current_user.tz] if current_user.tz in _tz_mapping() else current_user.tz,
            'notif_type': current_user.notification_type,
        }

    @api.model
    def get_latest_chats(self, limit=8):
        """
        Latest direct-message chats for the current user — mirrors the
        Discuss "Chats" tab: one record per 1:1 chat channel, with that
        channel's most recent message.
        """
        try:
            partner = self.env.user.partner_id
            Member = self.env['discuss.channel.member']
            Message = self.env['mail.message']
            members = Member.search([('partner_id', '=', partner.id)])
            channels = members.mapped('channel_id').filtered(
                lambda c: c.channel_type == 'chat')
            rows = []
            for channel in channels:
                msg = Message.search(
                    [('model', '=', 'discuss.channel'),
                     ('res_id', '=', channel.id),
                     ('message_type', '=', 'comment')],
                    limit=1, order='date desc')
                if not msg:
                    continue
                author_id = msg.author_id.id if msg.author_id else 0
                rows.append({
                    'id': msg.id,
                    'channel_id': channel.id,
                    'channel_name': channel.name or '',
                    'author': msg.author_id.name or '',
                    'partner_id': author_id,
                    'is_self': bool(msg.author_id) and msg.author_id.id == partner.id,
                    'body': msg.body or '',
                    'date': msg.date,
                })
            rows.sort(key=lambda r: r['date'] or '', reverse=True)
            return rows[:limit]
        except Exception:
            return []

    @api.model
    def get_non_admin_user_details(self, user_id):
        """
         Retrieves details of currently logged in non-admin user
        """
        current_user = self.env.user
        allowed_companies = current_user.company_ids.read(
            ['id', 'name', 'email', 'phone', 'currency_id', 'parent_id', 'vat',
             'street', 'street2', 'state_id', 'country_id', 'zip'])
        return {
            'signature': current_user.signature,
            'groups_id': current_user.groups_id.ids,
            'model_access': current_user.groups_id.model_access.ids,
            'rule_groups': current_user.groups_id.rule_groups.ids,
            'action_id': current_user.action_id.name,
            'phone': current_user.partner_id.phone,
            'country': current_user.partner_id.country_id.name,
            'state': current_user.partner_id.state_id.name,
            'street': current_user.partner_id.street,
            'street2': current_user.partner_id.street2,
            'zip': current_user.partner_id.zip,
            'allowed_companies': allowed_companies,
            'job_position': current_user.employee_id.job_id.name
            if hasattr(current_user,
                       'employee_id') and current_user.employee_id else False,
            'default_company': {'id': current_user.company_id.id,
                                'name': current_user.company_id.name},
        }

    @api.model
    def get_change_pwd_view_id(self):
        """
            Retrieve the ID of the 'Change Password' dashboard form view.
        """
        return self.env.ref('cyllo_dashboard.view_change_password_own_form').id

    @api.model
    def get_groups(self):
        """
            Retrieve the IDs of the groups associated with the current user.
        """
        return self.env.user.groups_id.ids

    @api.model
    def toggle_auto_edit(self, auto_edit):
        self.env.user.sudo().write({
            'auto_edit': auto_edit
        })

    @api.model
    def get_auto_edit_value(self):
        return self.env.user.auto_edit

    @api.model
    def get_user_presence_kpi(self):
        """User counts for the dashboard Overview tab.

        Total users is split into internal (``share=False``) and portal
        (``share=True``) users. Presence buckets (online/away/offline) are
        derived from ``bus.presence`` records; active users without a
        presence record count as offline. Only ``active`` users are counted
        and the superuser is excluded.
        """
        Users = self.env['res.users'].sudo()
        base_domain = [('active', '=', True), ('id', '!=', SUPERUSER_ID)]
        total_ids = set(Users.search(base_domain).ids)
        internal_ids = set(
            Users.search(base_domain + [('share', '=', False)]).ids)
        portal_ids = set(
            Users.search(base_domain + [('share', '=', True)]).ids)
        online_ids, away_ids = set(), set()
        presences = []
        try:
            presences = self.env['bus.presence'].sudo().search(
                [('user_id', 'in', list(total_ids))])
            for presence in presences:
                if presence.user_id.id not in total_ids:
                    continue
                if presence.status == 'online':
                    online_ids.add(presence.user_id.id)
                elif presence.status == 'away':
                    away_ids.add(presence.user_id.id)
        except Exception:
            _logger.warning("Could not read bus.presence for user KPI",
                            exc_info=True)
        offline_ids = total_ids - online_ids - away_ids
        status_by_id = {p.user_id.id: p.status for p in presences
                        if p.user_id.id in total_ids}
        users_data = Users.search_read(list(base_domain),
                                       ['name', 'share'])
        status_order = {'online': 0, 'away': 1, 'offline': 2}
        heatmap_users = []
        for user_data in users_data:
            status = status_by_id.get(user_data['id'], 'offline')
            heatmap_users.append({
                'id': user_data['id'],
                'name': user_data.get('name') or '',
                'internal': not user_data.get('share'),
                'status': status,
            })
        heatmap_users.sort(key=lambda u: (status_order.get(u['status'], 3),
                                           (u['name'] or '').lower()))
        now = fields.Datetime.now()
        this_month_start = now - timedelta(days=30)
        prev_month_start = now - timedelta(days=60)
        new_this_month = Users.search_count(
            base_domain + [('create_date', '>=',
                            fields.Datetime.to_string(this_month_start))])
        new_prev_month = Users.search_count(
            base_domain + [('create_date', '>=',
                            fields.Datetime.to_string(prev_month_start)),
                           ('create_date', '<',
                            fields.Datetime.to_string(this_month_start))])
        if new_prev_month:
            user_growth = round(
                ((new_this_month - new_prev_month) / new_prev_month) * 100, 1)
        else:
            user_growth = 100.0 if new_this_month else 0.0
        return {
            'total': len(total_ids),
            'internal': len(internal_ids),
            'portal': len(portal_ids),
            'online': len(online_ids),
            'away': len(away_ids),
            'offline': len(offline_ids),
            'total_ids': sorted(total_ids),
            'internal_ids': sorted(internal_ids),
            'portal_ids': sorted(portal_ids),
            'online_ids': sorted(online_ids),
            'away_ids': sorted(away_ids),
            'offline_ids': sorted(offline_ids),
            'users': heatmap_users,
            'new_users': new_this_month,
            'user_growth': user_growth,
        }


class ChangePasswordOwn(models.TransientModel):
    """
        Model for changing own password.
    """
    _inherit = "change.password.own"

    old_password = fields.Char(string="Old Password")

    def action_change_password_dashboard(self):
        """
            Change password through dashboard.
            :return: dict: Action to reload.
        """
        user = self.env.user

        try:
            user._check_credentials(self.old_password,user_agent_env=None)
        except AccessDenied:
            raise ValidationError("Old password is incorrect.")
        self.env.user._change_password(self.new_password)
        self.unlink()
        return {'type': 'ir.actions.client', 'tag': 'reload'}


class WeatherSetupWizard(models.TransientModel):
    """
        Model for the dashboard's "Connect to OpenWeather API" setup
        dialog — the same transient-model pattern as the Change Password
        dialog above: form view in a target=new window, footer buttons,
        prefill via default_get, save through an object button.
    """
    _name = "weather.setup.wizard"
    _description = "Weather Settings Wizard"

    api_key = fields.Char()
    location_set = fields.Selection(
        selection=[('auto', 'Use Browser Location'),
                   ('manual', 'Manual Location')],
        default='auto')
    city = fields.Char()

    @api.model
    def get_wizard_form_view_id(self):
        """
            View id for the setup tile's doAction call, the same prefetch
            pattern as res.users.get_change_pwd_view_id.
        """
        return self.env.ref(
            'cyllo_dashboard.view_weather_settings_wizard_form').id

    @api.model
    def default_get(self, fields_list):
        """Prefill with the user's current weather settings. The API key
        intentionally stays blank — secrets don't round-trip to the
        client."""
        res = super().default_get(fields_list)
        user = self.env.user
        if 'location_set' in fields_list:
            res['location_set'] = user.location_set or 'auto'
        if 'city' in fields_list:
            res['city'] = user.city or ''
        return res

    def action_save_weather(self):
        """
            Write the setup to the calling user. sudo() follows the
            toggle_auto_edit self-service pattern: the fields are not in
            res.users' SELF_WRITEABLE_FIELDS whitelist.
        """
        self.ensure_one()
        if not self.api_key:
            raise UserError(_("The OpenWeather API key is required."))
        if self.location_set == 'manual' and not self.city:
            raise UserError(_("Set a city for manual location."))
        self.env.user.sudo().write({
            'api_key': self.api_key,
            'location_set': self.location_set,
            'city': self.location_set == 'manual' and self.city or False,
        })
        return {'type': 'ir.actions.act_window_close'}
