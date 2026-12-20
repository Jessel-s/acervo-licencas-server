"""Restaura os dados da nuvem (Supabase) neste computador quando o banco local esta vazio.

Usado em dois pontos:
  - sozinho, logo depois do login com uma conta da Central (reinstalacao ou computador novo);
  - pelo botao "Restaurar dados da nuvem" em Configuracoes.

Regras de seguranca: so le da nuvem (nunca apaga nem altera nada la), so grava aqui se o banco local
estiver vazio e faz uma copia de seguranca antes.
"""
import threading

from restaurar_supabase import (RESTORE_TABLES, create_restore_backup, get_cloud_rows,
                                local_database_has_operational_data, restore_to_sqlite, SQLITE_PATH)

_trava = threading.Lock()
_estado = {'aviso': None}

ROTULOS = (
    ('ativos', 'equipamento(s)'), ('usuarios', 'usuário(s)'), ('agendamentos', 'reserva(s)'),
    ('historico', 'registro(s) de histórico'), ('sessoes_uso', 'sessão(ões) de uso'),
    ('problemas', 'chamado(s)'), ('almox_produtos', 'produto(s) do almoxarifado'),
)


def _resumo(contagens):
    partes = [f'{contagens[tabela]} {rotulo}' for tabela, rotulo in ROTULOS if contagens.get(tabela)]
    return ', '.join(partes) or 'configurações'


def restaurar_agora(log=None, caminho=SQLITE_PATH):
    """Restaura se o banco local estiver vazio. Nunca levanta erro: devolve um dicionario
    {'status': 'restaurado'|'banco_com_dados'|'nuvem_vazia'|'em_andamento'|'erro', 'mensagem': ...}."""
    if not _trava.acquire(blocking=False):
        return {'status': 'em_andamento', 'mensagem': 'A restauração já está em andamento. Aguarde alguns segundos.'}
    try:
        if local_database_has_operational_data(caminho):
            return {'status': 'banco_com_dados',
                    'mensagem': 'Este computador já tem dados. A restauração só é permitida quando o banco local está vazio, '
                                'para não misturar nem apagar nada.'}
        rows = get_cloud_rows()
        if not any(rows.get(tabela) for tabela in RESTORE_TABLES if tabela != 'configuracoes_sistema'):
            return {'status': 'nuvem_vazia', 'mensagem': 'Não há dados deste cliente na nuvem para restaurar.'}
        if caminho.exists():
            create_restore_backup(caminho)
        restore_to_sqlite(rows, caminho)
        contagens = {tabela: len(registros) for tabela, registros in rows.items()}
        if log:
            log.info('Restauração da nuvem concluída: %s', contagens)
        return {'status': 'restaurado', 'contagens': contagens,
                'mensagem': f'Dados restaurados da nuvem: {_resumo(contagens)}.'}
    except Exception as erro:  # sem internet, sessão vencida, nuvem fora do ar...
        if log:
            log.warning('Restauração da nuvem não concluída: %s', erro)
        return {'status': 'erro',
                'mensagem': f'Não foi possível restaurar agora ({erro}). Confira a internet e tente de novo em Configurações.'}
    finally:
        _trava.release()


def _tarefa(log):
    resultado = restaurar_agora(log)
    if resultado['status'] == 'restaurado':
        _estado['aviso'] = {'mensagem': resultado['mensagem'] + ' Atualize a página para ver tudo.', 'categoria': 'success'}
    elif resultado['status'] == 'erro':
        _estado['aviso'] = {'mensagem': resultado['mensagem'], 'categoria': 'warning'}


def iniciar_em_segundo_plano(log=None):
    """Chamado depois do login: se o banco local esta vazio, restaura sem travar a tela."""
    try:
        if local_database_has_operational_data():
            return False
    except Exception:
        return False
    threading.Thread(target=_tarefa, args=(log,), name='restauracao-nuvem', daemon=True).start()
    return True


def pegar_aviso():
    """Devolve (uma unica vez) a mensagem do resultado da restauracao em segundo plano."""
    aviso, _estado['aviso'] = _estado['aviso'], None
    return aviso
