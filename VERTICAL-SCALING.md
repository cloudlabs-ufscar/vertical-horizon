# Escalonamento vertical de vCPU no Horizon (fork CloudLabs)

Este repositório (branch `dev`, base `stable/2026.2`) recebeu a interface do
escalonamento vertical de vCPU implementado no Nova (ver `VERTICAL-SCALING.md`
do repositório nova): um painel de administração para flavors verticais e uma
ação nas instâncias para mudar as vCPUs ao vivo. Segue a seção 9.2 do
`PATCH-GUIDE.md`.

| Commit | Conteúdo |
|---|---|
| `2427d7d31` | Painel, ação, detalhe da instância, API, configurações, testes |
| `271720527` | Correção: erros HTTP do `setVcpus` passam a aparecer para o usuário |
| `d1bb0e6a4` | Rótulo "Changing vCPUs" para o estado de tarefa `setting_vcpus` |
| branch `feature/autocare-toggle` | Toggle de Autocare (Enable/Disable) nas instâncias, linha no detalhe, aviso no Change vCPUs |

## 1. O que mudou, como e por quê

### 1.1 Project → Compute → Instances: ação **Change vCPUs**

**O quê.** Ação de linha que abre um formulário com as opções `mín..máx`
(a atual vem marcada) e chama `setVcpus`. A página de detalhe da instância
mostra `N vCPU now (min X, max Y, changed live)`.

**Como.**

- `dashboards/project/instances/tables.py`: `SetVcpusLink`. Só aparece se a
  instância estiver `ACTIVE`, sem task em andamento, se o flavor for vertical
  (`api.nova.flavor_vcpus_limits`, memorizado por flavor), se a API do compute
  suportar a 2.105 e se a política `os_compute_api:servers:set_vcpus` permitir.
- `forms.py`: `SetVcpusForm`; `views.py`: `SetVcpusView` (e `_get_vcpus` no
  detalhe); `urls.py`: `instances/<id>/set_vcpus`; templates `set_vcpus.html`
  e `_set_vcpus.html`; `_detail_overview.html`.

**Por quê.** O guia pede que a ação só apareça para instâncias verticais e
quando a política permite, para não confundir quem usa flavors estáticos.

### 1.1.1 Toggle de **Autocare**

**O quê.** Ações **Enable Autocare** / **Disable Autocare** nas instâncias
(Project → Compute → Instances e Admin → Compute → Instances; também em lote,
selecionando várias). Com o Autocare ligado, o nova-compute muda as vCPUs da
instância sozinho, dentro dos limites do flavor, seguindo as decisões do
sleepcycle (ver `tools/sleepcycle/README.md` no repositório nova). O detalhe
da instância mostra a linha **Autocare** (On/Off) e o formulário **Change
vCPUs** avisa que, com o Autocare ligado, o Nova pode mudar as vCPUs de novo.

**Como.** O Autocare é o metadata `autocare=true` da instância
(`OPENSTACK_NOVA_AUTOCARE_METADATA_KEY`, que deve ser igual ao
`[autocare] metadata_key` do nova). `api.nova.server_autocare_set()` grava ou
apaga a chave; `server_autocare_enabled()` lê. **Enable** só aparece para
instâncias de flavor vertical com o Autocare desligado; **Disable**, para as
que o têm ligado (mesmo que o flavor deixe de ser vertical). Políticas:
`os_compute_api:server-metadata:create` e `:delete`. Pela CLI, o equivalente é
`openstack server set --property autocare=true <vm>` /
`openstack server unset --property autocare <vm>`.

### 1.2 Admin → Compute → **Vertical Flavors**

**O quê.** Painel novo que:

- lista só os flavors verticais: faixa de vCPUs, estratégia de Placement, RAM,
  disco, público e quantas instâncias usam cada um;
- cria um flavor vertical em um passo (nome, ID, vCPUs mín/máx, RAM, discos,
  estratégia, público ou projetos com acesso);
- edita o teto e a estratégia de um flavor existente;
- apaga flavors.

**Como.** `dashboards/admin/vertical_flavors/` (`panel.py`, `tables.py`,
`forms.py`, `views.py`, `urls.py`, templates) e o arquivo de habilitação
`enabled/_2155_admin_vertical_flavors_panel.py`. Validação no formulário:
máximo > mínimo e, se configurado, máximo ≤ `VERTICAL_SCALING_MAX_VCPUS`.
Se a gravação dos extra specs falhar depois de criar o flavor, o flavor é
apagado.

**Por quê.** Evita deixar um flavor "meio vertical" e faz a validação cruzada
que os metadefs do Glance (Update Metadata) não fazem. A tela de edição avisa
que instâncias existentes mantêm os limites com que foram criadas: o Nova
guarda uma cópia do flavor em cada instância.

### 1.3 Camada de API (`openstack_dashboard/api/nova.py`)

| Função | Faz |
|---|---|
| `vertical_scaling_supported(request)` | opção ligada **e** API com a 2.105 |
| `flavor_vcpus_limits(request, flavor_id)` | `(mín, máx)` de um flavor vertical, ou `None` |
| `flavor_vcpus_max_from_extras(vcpus, extras)` | teto a partir dos extra specs |
| `server_vcpus(request, id)` | `vcpus_current/min/max` do servidor (GET na 2.105) |
| `server_set_vcpus(request, id, n)` | ação `setVcpus` |

As chamadas usam a sessão do openstacksdk com a microversão 2.105, porque o
novaclient não conhece essa microversão. Recurso registrado em
`api/microversions.py` como `vertical_scaling`.

**Correção (`271720527`).** Requisições cruas pelo proxy do SDK não levantam
exceção em erro HTTP. Sem a correção, um `setVcpus` recusado (400 fora da
faixa, 409 por quota ou host cheio) aparecia como "enviado". Agora
`openstack.exceptions.raise_from_response()` transforma o erro numa mensagem
para o usuário.

### 1.4 Configurações e políticas

| Configuração (`local_settings.py`) | Padrão | Efeito |
|---|---|---|
| `OPENSTACK_NOVA_VERTICAL_SCALING` | `True` | liga a ação, a linha de vCPUs no detalhe e o painel |
| `OPENSTACK_NOVA_AUTOCARE_METADATA_KEY` | `autocare` | chave de metadata do Autocare (igual ao `[autocare] metadata_key` do nova) |
| `VERTICAL_SCALING_MAX_VCPUS` | `0` (sem limite) | teto aceito no formulário (espelha `[compute] max_vcpus_per_instance` do Nova) |

Políticas: `os_compute_api:servers:set_vcpus` (padrão
`rule:project_member_or_admin`) adicionada em `conf/nova_policy.yaml` e
`conf/default_policies/nova.yaml`.

### 1.5 Testes

- `dashboards/admin/vertical_flavors/tests.py`: lista, criação, rollback,
  validação, edição, painel desligado.
- `dashboards/project/instances/test_vertical_scaling.py`: formulário, view,
  erro da API, visibilidade da ação.
- `test/unit/api/test_nova.py`: `VerticalScalingApiTests`.
- Nas settings de teste o recurso fica desligado (ele faz chamadas de API
  extras); os testes próprios ligam com `override_settings`.
- Suíte completa do `openstack_dashboard`: 1.592 testes passando.

## 2. Como usar

**Criar um flavor vertical:** *Admin → Compute → Vertical Flavors → Create
Vertical Flavor*. O mínimo é o número de vCPUs com que a VM boota; o máximo é o
que ela pode ter ao vivo.

**Mudar as vCPUs de uma instância:** *Project → Compute → Instances*, menu da
instância → **Change vCPUs** → escolher o número → **Change vCPUs**. A mudança é
assíncrona; a coluna de tarefa mostra "Changing vCPUs" enquanto acontece e o
detalhe mostra o novo valor. A aba *Action Log* registra `set_vcpus`.

**Desligar o recurso:** `OPENSTACK_NOVA_VERTICAL_SCALING = False` no
`local_settings.py`.

## 3. Não implementado

- No *Launch Instance* (AngularJS) a coluna de vCPUs ainda mostra só o mínimo
  (o guia sugere "2–8"): o passo carrega os flavors sem extra specs, e a
  mudança exige alterar e testar o código JavaScript.
- Não há comando no `openstackclient`; a CLI equivalente está no repositório
  nova (`tools/vertical-vcpus`).
