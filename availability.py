from datetime import datetime, timedelta


def parse_datetime_value(value):
    """Convert stored ISO datetime values to datetime objects."""
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def formatar_data_hora(valor, com_segundos=False):
    """'21/12/2026 20:15' a partir de data guardada como texto ISO ou como datetime. '' se vazia ou invalida."""
    momento = parse_datetime_value(valor)
    if not momento:
        return ''
    return momento.strftime('%d/%m/%Y %H:%M:%S' if com_segundos else '%d/%m/%Y %H:%M')


def filtrar_por_dias(query, coluna, data_inicio, data_fim):
    """Filtra uma coluna de data guardada como TEXTO ('2026-12-21T10:00' ou '2026-12-21 10:00') pelos dias
    informados (AAAA-MM-DD), do primeiro ao ultimo dia inclusive. Datas invalidas sao ignoradas.
    Compara so o dia: assim vale para os dois formatos, inclusive no ultimo dia."""
    try:
        if data_inicio:
            query = query.filter(coluna >= datetime.strptime(data_inicio, '%Y-%m-%d').strftime('%Y-%m-%d'))
        if data_fim:
            dia_seguinte = datetime.strptime(data_fim, '%Y-%m-%d') + timedelta(days=1)
            query = query.filter(coluna < dia_seguinte.strftime('%Y-%m-%d'))
    except ValueError:
        pass
    return query


LIMITE_LINHAS = 2000   # linhas por tela de historico; acima disso pede-se para refinar o periodo


def limitar_linhas(query, limite=LIMITE_LINHAS):
    """Executa a consulta (ja ordenada, mais recentes primeiro) trazendo no maximo `limite` linhas.
    Devolve (linhas, atingiu_o_limite). Evita telas de centenas de MB quando o historico cresce."""
    linhas = query.limit(limite + 1).all()
    return linhas[:limite], len(linhas) > limite


def schedule_start(data_uso, hora_inicio):
    """Build the requested schedule start datetime."""
    hours, minutes = (int(part) for part in hora_inicio.split(':'))
    return datetime.strptime(data_uso, '%Y-%m-%d').replace(
        hour=hours, minute=minutes
    )


def is_available_after_return(data_uso, hora_inicio, previsao_devolucao):
    """Return whether an item is available at the requested schedule start."""
    requested_start = schedule_start(data_uso, hora_inicio)
    predicted_return = parse_datetime_value(previsao_devolucao)
    return bool(predicted_return and requested_start >= predicted_return)


# ---- Reservas que podem durar mais de um dia (data de retirada + data de devolução) ----

def data_fim_do_agendamento(agendamento):
    """Data em que o equipamento volta. Reservas antigas não têm: valem no mesmo dia da retirada."""
    return (getattr(agendamento, 'data_devolucao', None) or agendamento.data_uso or '').strip()


def _momento(data, hora, hora_padrao):
    """'AAAA-MM-DD' + 'HH:MM' -> datetime; None se a data não for válida."""
    if not data:
        return None
    try:
        h, m = (int(parte) for parte in (hora or hora_padrao).split(':'))
        return datetime.strptime(data, '%Y-%m-%d').replace(hour=h, minute=m)
    except (TypeError, ValueError):
        return None


def montar_momento(data, hora):
    """Data 'AAAA-MM-DD' + hora 'HH:MM' -> datetime (None se inválido)."""
    return _momento(data, hora, '00:00')


def periodo_do_agendamento(agendamento, hora_ini_padrao='07:00', hora_fim_padrao='18:00'):
    """(inicio, fim) da reserva como datetimes, ou None se os dados forem inválidos."""
    inicio = _momento(agendamento.data_uso, agendamento.horario_retirada, hora_ini_padrao)
    fim = _momento(data_fim_do_agendamento(agendamento), agendamento.horario_devolucao, hora_fim_padrao)
    if inicio is None or fim is None:
        return None
    return inicio, fim


def periodos_se_sobrepoem(inicio_a, fim_a, inicio_b, fim_b, tolerancia_min=10):
    """Há conflito quando os períodos se cruzam por mais que a tolerância (um pode começar até 10 min antes do outro terminar)."""
    from datetime import timedelta
    folga = timedelta(minutes=tolerancia_min)
    return inicio_a < fim_b - folga and fim_a > inicio_b + folga


def formatar_data_br(data_iso):
    try:
        return datetime.strptime(data_iso, '%Y-%m-%d').strftime('%d/%m/%Y')
    except (TypeError, ValueError):
        return data_iso or ''
