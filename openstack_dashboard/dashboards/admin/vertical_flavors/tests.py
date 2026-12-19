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
from openstack.compute.v2 import flavor as sdk_flavor

from openstack_dashboard import api
from openstack_dashboard.dashboards.admin.vertical_flavors import forms
from openstack_dashboard.test import helpers as test


INDEX_URL = reverse('horizon:admin:vertical_flavors:index')
CREATE_URL = reverse('horizon:admin:vertical_flavors:create')


def _flavor(flavor_id, name, vcpus, extra_specs, is_public=True):
    return sdk_flavor.Flavor(id=flavor_id, name=name, vcpus=vcpus, ram=1024,
                             disk=10, swap=0, ephemeral=0,
                             is_public=is_public, extra_specs=extra_specs)


@override_settings(OPENSTACK_NOVA_VERTICAL_SCALING=True)
class VerticalFlavorsViewTests(test.BaseAdminViewTests):

    def setUp(self):
        super().setUp()
        self.vertical = _flavor('v1', 'm1.vertical', 2,
                                {'hw:vcpus_max': '8',
                                 'hw:vcpus_placement': 'max'})
        self.static = _flavor('s1', 'm1.static', 2, {})
        self.not_vertical = _flavor('n1', 'm1.flat', 4,
                                    {'hw:vcpus_max': '4'})

    @test.create_mocks({api.nova: ('flavor_list', 'server_list')})
    def test_index_lists_only_vertical_flavors(self):
        self.mock_flavor_list.return_value = [
            self.static, self.vertical, self.not_vertical]
        server = mock.Mock(flavor={'id': 'v1'})
        self.mock_server_list.return_value = ([server, server], False)

        res = self.client.get(INDEX_URL)

        self.assertTemplateUsed(res, 'horizon/common/_data_table_view.html')
        data = res.context['table'].data
        self.assertEqual(['v1'], [f.id for f in data])
        self.assertEqual((2, 8, 'max', 2),
                         (data[0].vcpus_min, data[0].vcpus_max,
                          data[0].placement, data[0].instances))
        self.mock_flavor_list.assert_called_once_with(
            test.IsHttpRequest(), is_public=None, get_extras=True)
        self.mock_server_list.assert_called_once_with(
            test.IsHttpRequest(), search_opts={'all_tenants': True})

    @test.create_mocks({api.nova: ('flavor_list',)})
    def test_index_without_vertical_flavors(self):
        self.mock_flavor_list.return_value = [self.static]
        res = self.client.get(INDEX_URL)
        self.assertEqual([], res.context['table'].data)

    def _create_data(self, **kw):
        data = {'name': 'm1.vertical', 'flavor_id': 'auto',
                'vcpus_min': 2, 'vcpus_max': 8, 'memory_mb': 1024,
                'disk_gb': 10, 'eph_gb': 0, 'swap_mb': 0,
                'placement': '', 'is_public': 'on'}
        data.update(kw)
        return data

    @test.create_mocks({api.nova: ('flavor_create', 'flavor_extra_set'),
                        api.keystone: ('tenant_list',)})
    def test_create(self):
        self.mock_tenant_list.return_value = [self.tenants.list(), False]
        self.mock_flavor_create.return_value = self.vertical

        res = self.client.post(CREATE_URL,
                               self._create_data(placement='current'))

        self.assertNoFormErrors(res)
        self.assertRedirectsNoFollow(res, INDEX_URL)
        self.mock_flavor_create.assert_called_once_with(
            test.IsHttpRequest(), 'm1.vertical', 1024, 2, 10,
            flavorid='auto', ephemeral=0, swap=0, is_public=True)
        self.mock_flavor_extra_set.assert_called_once_with(
            test.IsHttpRequest(), 'v1',
            {'hw:vcpus_max': '8', 'hw:vcpus_placement': 'current'})

    @test.create_mocks({api.nova: ('flavor_create', 'flavor_extra_set',
                                   'flavor_delete'),
                        api.keystone: ('tenant_list',)})
    def test_create_rolls_back_when_extra_specs_fail(self):
        self.mock_tenant_list.return_value = [self.tenants.list(), False]
        self.mock_flavor_create.return_value = self.vertical
        self.mock_flavor_extra_set.side_effect = self.exceptions.nova

        self.client.post(CREATE_URL, self._create_data())

        self.mock_flavor_delete.assert_called_once_with(
            test.IsHttpRequest(), 'v1')

    @test.create_mocks({api.nova: ('flavor_create',),
                        api.keystone: ('tenant_list',)})
    def test_create_max_must_be_greater_than_min(self):
        self.mock_tenant_list.return_value = [self.tenants.list(), False]
        res = self.client.post(CREATE_URL, self._create_data(vcpus_max=2))
        self.assertFormErrors(res, 1)
        self.mock_flavor_create.assert_not_called()

    @override_settings(VERTICAL_SCALING_MAX_VCPUS=4)
    def test_check_vcpus_range_cap(self):
        self.assertRaises(forms.ValidationError,
                          forms._check_vcpus_range, 2, 8)
        forms._check_vcpus_range(2, 4)

    @test.create_mocks({api.nova: ('flavor_get', 'flavor_get_extras',
                                   'flavor_extra_set', 'flavor_extra_delete')})
    def test_update(self):
        self.mock_flavor_get.return_value = self.vertical
        self.mock_flavor_get_extras.return_value = dict(
            self.vertical.extra_specs)
        url = reverse('horizon:admin:vertical_flavors:update', args=['v1'])

        res = self.client.get(url)
        self.assertTemplateUsed(res, 'admin/vertical_flavors/update.html')

        res = self.client.post(url, {'flavor_id': 'v1', 'vcpus_max': 12,
                                     'placement': ''})
        self.assertNoFormErrors(res)
        self.assertRedirectsNoFollow(res, INDEX_URL)
        self.mock_flavor_extra_set.assert_called_once_with(
            test.IsHttpRequest(), 'v1', {'hw:vcpus_max': '12'})
        self.mock_flavor_extra_delete.assert_called_once_with(
            test.IsHttpRequest(), 'v1', ['hw:vcpus_placement'])

    @override_settings(OPENSTACK_NOVA_VERTICAL_SCALING=False)
    def test_panel_hidden_when_disabled(self):
        res = self.client.get(INDEX_URL)
        self.assertEqual(403, res.status_code)
