# Licensed under the Apache License, Version 2.0 (the "License"); you may
# not use this file except in compliance with the License. You may obtain
# a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
# WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
# License for the specific language governing permissions and limitations
# under the License.

from unittest import mock

from django.test.utils import override_settings
from django.urls import reverse

from openstack_dashboard import api
from openstack_dashboard.dashboards.project.instances import tables
from openstack_dashboard.test import helpers


INDEX_URL = reverse('horizon:project:instances:index')


@override_settings(OPENSTACK_NOVA_VERTICAL_SCALING=True)
class SetVcpusTests(helpers.TestCase):

    def _url(self, server):
        return reverse('horizon:project:instances:set_vcpus',
                       args=[server.id])

    @helpers.create_mocks({api.nova: ('server_vcpus',)})
    def test_get(self):
        server = self.servers.first()
        self.mock_server_vcpus.return_value = {
            'vcpus_current': 3, 'vcpus_min': 2, 'vcpus_max': 6}

        res = self.client.get(self._url(server))

        self.assertTemplateUsed(res, 'project/instances/set_vcpus.html')
        choices = [c[0] for c in res.context['form'].fields['vcpus'].choices]
        self.assertEqual(['2', '3', '4', '5', '6'], choices)
        self.assertEqual('3', res.context['form'].fields['vcpus'].initial)

    @helpers.create_mocks({api.nova: ('server_vcpus',)})
    def test_get_warns_when_autocare_is_on(self):
        server = self.servers.first()
        self.mock_server_vcpus.return_value = {
            'vcpus_current': 3, 'vcpus_min': 2, 'vcpus_max': 6,
            'autocare': True}
        res = self.client.get(self._url(server))
        self.assertContains(res, 'Autocare is on')
        self.mock_server_vcpus.return_value['autocare'] = False
        res = self.client.get(self._url(server))
        self.assertNotContains(res, 'Autocare is on')

    @helpers.create_mocks({api.nova: ('server_vcpus',)})
    def test_get_static_flavor_redirects(self):
        server = self.servers.first()
        self.mock_server_vcpus.return_value = {
            'vcpus_current': 2, 'vcpus_min': 2, 'vcpus_max': None}
        res = self.client.get(self._url(server))
        self.assertRedirectsNoFollow(res, INDEX_URL)

    @helpers.create_mocks({api.nova: ('server_vcpus', 'server_set_vcpus')})
    def test_post(self):
        server = self.servers.first()
        self.mock_server_vcpus.return_value = {
            'vcpus_current': 2, 'vcpus_min': 2, 'vcpus_max': 6}

        res = self.client.post(self._url(server),
                               {'instance_id': server.id, 'vcpus': '5'})

        self.assertNoFormErrors(res)
        self.assertRedirectsNoFollow(res, INDEX_URL)
        self.mock_server_set_vcpus.assert_called_once_with(
            helpers.IsHttpRequest(), server.id, '5')

    @helpers.create_mocks({api.nova: ('server_vcpus', 'server_set_vcpus')})
    def test_post_api_error(self):
        server = self.servers.first()
        self.mock_server_vcpus.return_value = {
            'vcpus_current': 2, 'vcpus_min': 2, 'vcpus_max': 6}
        self.mock_server_set_vcpus.side_effect = self.exceptions.nova

        res = self.client.post(self._url(server),
                               {'instance_id': server.id, 'vcpus': '6'})

        self.assertRedirectsNoFollow(res, INDEX_URL)

    @helpers.create_mocks({api.nova: ('server_vcpus',)})
    def test_post_out_of_range_choice(self):
        server = self.servers.first()
        self.mock_server_vcpus.return_value = {
            'vcpus_current': 2, 'vcpus_min': 2, 'vcpus_max': 6}
        res = self.client.post(self._url(server),
                               {'instance_id': server.id, 'vcpus': '7'})
        self.assertFormErrors(res, 1)


class SetVcpusLinkTests(helpers.TestCase):

    def _allowed(self, server):
        action = tables.SetVcpusLink()
        return action.allowed(mock.Mock(), server)

    def _server(self, status='ACTIVE', task=None):
        server = self.servers.first()
        server.status = status
        setattr(server, 'OS-EXT-STS:task_state', task)
        server.flavor = {'id': 'v1'}
        return server

    @override_settings(OPENSTACK_NOVA_VERTICAL_SCALING=True)
    @mock.patch.object(api.nova, 'flavor_vcpus_limits', return_value=(2, 6))
    @mock.patch.object(api.nova, 'is_feature_available', return_value=True)
    def test_allowed_for_vertical_active_instance(self, mock_feat,
                                                  mock_limits):
        self.assertTrue(self._allowed(self._server()))
        self.assertFalse(self._allowed(self._server(status='SHUTOFF')))
        self.assertFalse(self._allowed(self._server(task='rebooting')))
        mock_limits.return_value = None
        self.assertFalse(self._allowed(self._server()))

    @override_settings(OPENSTACK_NOVA_VERTICAL_SCALING=True)
    @mock.patch.object(api.nova, 'is_feature_available', return_value=False)
    def test_not_allowed_when_api_too_old(self, mock_feat):
        self.assertFalse(self._allowed(self._server()))

    @override_settings(OPENSTACK_NOVA_VERTICAL_SCALING=False)
    @mock.patch.object(api.nova, 'is_feature_available')
    def test_not_allowed_when_disabled(self, mock_feat):
        self.assertFalse(self._allowed(self._server()))
        mock_feat.assert_not_called()


class AutocareActionsTests(helpers.TestCase):

    def _server(self, autocare=None, status='ACTIVE'):
        server = self.servers.first()
        server.status = status
        setattr(server, 'OS-EXT-STS:task_state', None)
        server.flavor = {'id': 'v1'}
        server.metadata = {} if autocare is None else {'autocare': autocare}
        return server

    def _allowed(self, cls, server):
        return cls().allowed(mock.Mock(), server)

    @override_settings(OPENSTACK_NOVA_VERTICAL_SCALING=True)
    @mock.patch.object(api.nova, 'flavor_vcpus_limits', return_value=(2, 6))
    @mock.patch.object(api.nova, 'is_feature_available', return_value=True)
    def test_enable_shown_only_when_off(self, mock_feat, mock_limits):
        self.assertTrue(self._allowed(tables.EnableAutocare, self._server()))
        self.assertTrue(self._allowed(tables.EnableAutocare,
                                      self._server('false')))
        self.assertFalse(self._allowed(tables.EnableAutocare,
                                       self._server('true')))
        # also for a stopped instance: Autocare applies when it runs
        self.assertTrue(self._allowed(tables.EnableAutocare,
                                      self._server(status='SHUTOFF')))

    @override_settings(OPENSTACK_NOVA_VERTICAL_SCALING=True)
    @mock.patch.object(api.nova, 'flavor_vcpus_limits', return_value=None)
    @mock.patch.object(api.nova, 'is_feature_available', return_value=True)
    def test_enable_needs_vertical_flavor(self, mock_feat, mock_limits):
        self.assertFalse(self._allowed(tables.EnableAutocare,
                                       self._server()))

    @override_settings(OPENSTACK_NOVA_VERTICAL_SCALING=False)
    def test_enable_hidden_when_feature_off(self):
        self.assertFalse(self._allowed(tables.EnableAutocare,
                                       self._server()))

    def test_disable_shown_only_when_on(self):
        self.assertTrue(self._allowed(tables.DisableAutocare,
                                      self._server('true')))
        self.assertFalse(self._allowed(tables.DisableAutocare,
                                       self._server()))
        self.assertFalse(self._allowed(tables.DisableAutocare,
                                       self._server('no')))

    @mock.patch.object(api.nova, 'server_autocare_set')
    def test_actions_call_api(self, mock_set):
        request = mock.Mock()
        tables.EnableAutocare().action(request, 'sid')
        mock_set.assert_called_with(request, 'sid', True)
        tables.DisableAutocare().action(request, 'sid')
        mock_set.assert_called_with(request, 'sid', False)

    def test_actions_in_project_and_admin_tables(self):
        from openstack_dashboard.dashboards.admin.instances import (
            tables as admin_tables)
        for table in (tables.InstancesTable, admin_tables.AdminInstancesTable):
            names = [a.name for a in table._meta.row_actions]
            self.assertIn('enable_autocare', names)
            self.assertIn('disable_autocare', names)
