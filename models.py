from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import Integer, String, Text, ForeignKey, DateTime, Float, Boolean, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from datetime import datetime

db = SQLAlchemy()

class Ativo(db.Model):
    __tablename__ = 'notebooks'
    id: Mapped[str] = mapped_column(String, primary_key=True)
    numero_carrinho: Mapped[int] = mapped_column(Integer, unique=True, nullable=True)
    tipo: Mapped[str] = mapped_column(String, default='Notebook')
    modelo: Mapped[str] = mapped_column(String, nullable=True)
    numero_serie: Mapped[str] = mapped_column(String, nullable=True)
    data_compra: Mapped[str] = mapped_column(Text, nullable=True) # CORREÇÃO DEFINITIVA: Usar Text para evitar conversão automática de data pelo SQLAlchemy.
    status: Mapped[str] = mapped_column(String, default='Disponível')
    localizacao: Mapped[str] = mapped_column(String, nullable=True)
    observacoes: Mapped[str] = mapped_column(Text, nullable=True)
    data_cadastro: Mapped[str] = mapped_column(Text, default=lambda: datetime.now().isoformat())


# Compatibilidade temporaria para as rotas e o banco SQLite legado.
Notebook = Ativo

class ConfiguracaoSistema(db.Model):
    __tablename__ = 'configuracoes_sistema'
    chave: Mapped[str] = mapped_column(String, primary_key=True)
    valor: Mapped[str] = mapped_column(String, nullable=True)

class SessaoUso(db.Model):
    __tablename__ = 'sessoes_uso'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    turma: Mapped[str] = mapped_column(String, nullable=True)
    professor: Mapped[str] = mapped_column(String, nullable=True)
    programa: Mapped[str] = mapped_column(String, nullable=True)
    data_inicio: Mapped[str] = mapped_column(Text, default=lambda: datetime.now().isoformat())
    quantidade_notebooks: Mapped[int] = mapped_column(Integer, nullable=True)
    observacoes: Mapped[str] = mapped_column(Text, nullable=True)
    previsao_devolucao: Mapped[str] = mapped_column(Text, nullable=True)
    usuario_movimentacao: Mapped[str] = mapped_column(String, nullable=True)

class Problema(db.Model):
    __tablename__ = 'problemas'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    notebook_id: Mapped[str] = mapped_column(ForeignKey('notebooks.id', ondelete='CASCADE'), nullable=True)
    tipo_problema: Mapped[str] = mapped_column(String, nullable=True)
    descricao: Mapped[str] = mapped_column(Text, nullable=True)
    data_registro: Mapped[str] = mapped_column(Text, default=lambda: datetime.now().isoformat())
    responsavel: Mapped[str] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=True)
    prioridade: Mapped[str] = mapped_column(String, default='Normal')
    categoria: Mapped[str] = mapped_column(String, default='Hardware')
    parecer_tecnico: Mapped[str] = mapped_column(Text, nullable=True)
    local_incidente: Mapped[str] = mapped_column(String, default='NÃO INFORMADO')
    data_resolucao: Mapped[str] = mapped_column(Text, nullable=True)
    tecnico: Mapped[str] = mapped_column(String, nullable=True)        # quem assumiu o atendimento
    data_inicio: Mapped[str] = mapped_column(Text, nullable=True)      # quando o atendimento comecou


class ProblemaAndamento(db.Model):
    """Linha do tempo do chamado: abertura, inicio, notas, pecas, resolucao e reabertura. So se acrescenta, nunca se altera."""
    __tablename__ = 'problema_andamentos'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    problema_id: Mapped[int] = mapped_column(ForeignKey('problemas.id', ondelete='CASCADE'), nullable=False)
    tipo: Mapped[str] = mapped_column(String, nullable=False, default='Nota')   # Abertura | Início | Nota | Peça | Resolução | Reabertura
    texto: Mapped[str] = mapped_column(Text, nullable=True)
    usuario: Mapped[str] = mapped_column(String, nullable=True)
    data: Mapped[str] = mapped_column(Text, default=lambda: datetime.now().isoformat(timespec='seconds'))


class ProblemaPeca(db.Model):
    """Peca ou custo lancado no chamado. Com produto_id baixa o estoque do Almoxarifado; sem ele e um custo avulso."""
    __tablename__ = 'problema_pecas'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    problema_id: Mapped[int] = mapped_column(ForeignKey('problemas.id', ondelete='CASCADE'), nullable=False)
    produto_id: Mapped[int] = mapped_column(Integer, nullable=True)           # almox_produtos.id (sem FK: o custo fica mesmo se o produto sair do catalogo)
    descricao: Mapped[str] = mapped_column(String, nullable=False)
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    custo_unitario: Mapped[float] = mapped_column(Float, nullable=True, default=0.0)
    usuario: Mapped[str] = mapped_column(String, nullable=True)
    data: Mapped[str] = mapped_column(Text, default=lambda: datetime.now().isoformat(timespec='seconds'))


class Usuario(db.Model):
    __tablename__ = 'usuarios'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    password: Mapped[str] = mapped_column(String, nullable=False)
    perm_movimentacao: Mapped[bool] = mapped_column(Boolean, default=False)
    perm_cadastro: Mapped[bool] = mapped_column(Boolean, default=False)
    perm_config: Mapped[bool] = mapped_column(Boolean, default=False)
    perm_kiosk: Mapped[bool] = mapped_column(Boolean, default=False)
    perm_chamados: Mapped[bool] = mapped_column(Boolean, default=False)
    perm_ajuda: Mapped[bool] = mapped_column(Boolean, default=False)
    perm_almoxarifado: Mapped[bool] = mapped_column(Boolean, default=False)
    last_login: Mapped[str] = mapped_column(Text, nullable=True)

class Historico(db.Model):
    __tablename__ = 'historico'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id_etiqueta: Mapped[str] = mapped_column(String, nullable=True)
    acao: Mapped[str] = mapped_column(String, nullable=True)
    usuario_movimentacao: Mapped[str] = mapped_column(String, nullable=True)
    responsavel: Mapped[str] = mapped_column(String, default='-') # Manter como string
    data: Mapped[str] = mapped_column(Text, default=lambda: datetime.now().isoformat())
    obs: Mapped[str] = mapped_column(Text, nullable=True)

class Agendamento(db.Model):
    __tablename__ = 'agendamentos'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    solicitante: Mapped[str] = mapped_column(String, nullable=True)
    data_uso: Mapped[str] = mapped_column(String, nullable=True)
    periodo: Mapped[str] = mapped_column(String, nullable=True)
    quantidade: Mapped[int] = mapped_column(Integer, nullable=True)
    finalidade: Mapped[str] = mapped_column(Text, nullable=True)
    itens_reservados: Mapped[str] = mapped_column(Text, nullable=True)
    horario_retirada: Mapped[str] = mapped_column(String, nullable=True)
    horario_devolucao: Mapped[str] = mapped_column(String, nullable=True)
    # Dia em que o equipamento volta. Vazio (reservas antigas) = mesmo dia da retirada.
    data_devolucao: Mapped[str] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default='Agendado')
    data_criacao: Mapped[str] = mapped_column(Text, default=lambda: datetime.now().isoformat())
    registrado_por: Mapped[str] = mapped_column(String, nullable=True)
    codigo_reserva: Mapped[str] = mapped_column(String, nullable=True)

class AlmoxEndereco(db.Model):
    """Local fisico do almoxarifado: deposito, corredor, prateleira, nivel e posicao (codigo ex.: A-03-02-B)."""
    __tablename__ = 'almox_enderecos'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    codigo: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    deposito: Mapped[str] = mapped_column(String, nullable=True)
    corredor: Mapped[str] = mapped_column(String, nullable=True)
    prateleira: Mapped[str] = mapped_column(String, nullable=True)
    nivel: Mapped[str] = mapped_column(String, nullable=True)
    posicao: Mapped[str] = mapped_column(String, nullable=True)
    descricao: Mapped[str] = mapped_column(String, nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)


class AlmoxProduto(db.Model):
    __tablename__ = 'almox_produtos'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sku: Mapped[str] = mapped_column(String, unique=True)
    nome: Mapped[str] = mapped_column(String, nullable=False)
    categoria: Mapped[str] = mapped_column(String, nullable=True)
    quantidade_atual: Mapped[int] = mapped_column(Integer, default=0)
    estoque_minimo: Mapped[int] = mapped_column(Integer, default=5)
    custo_unitario: Mapped[float] = mapped_column(Float, default=0.0)
    # Cadastro completo (Fase 1). Em bancos antigos estes campos nascem vazios (NULL).
    unidade: Mapped[str] = mapped_column(String, nullable=True, default='UN')
    codigo_barras: Mapped[str] = mapped_column(String, nullable=True)
    marca: Mapped[str] = mapped_column(String, nullable=True)
    fornecedor: Mapped[str] = mapped_column(String, nullable=True)
    descricao: Mapped[str] = mapped_column(Text, nullable=True)
    estoque_maximo: Mapped[int] = mapped_column(Integer, nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=True, default=True)
    endereco_id: Mapped[int] = mapped_column(ForeignKey('almox_enderecos.id'), nullable=True)

    endereco = db.relationship('AlmoxEndereco', lazy='joined')

class AlmoxMovimentacao(db.Model):
    __tablename__ = 'almox_movimentacoes'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    produto_id: Mapped[int] = mapped_column(ForeignKey('almox_produtos.id'))
    tipo: Mapped[str] = mapped_column(String) # 'ENTRADA' ou 'SAIDA'
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False)
    usuario: Mapped[str] = mapped_column(String, nullable=True)
    destino_id: Mapped[str] = mapped_column(String, nullable=True)
    data_movimentacao: Mapped[str] = mapped_column(Text, default=lambda: datetime.now().isoformat())
    observacao: Mapped[str] = mapped_column(Text, nullable=True)
    motivo: Mapped[str] = mapped_column(String, nullable=True)       # compra, consumo, perda, devolucao, ajuste...
    documento: Mapped[str] = mapped_column(String, nullable=True)    # nota fiscal ou documento de origem
    setor: Mapped[str] = mapped_column(String, nullable=True)        # setor / centro de custo


class AlmoxInventario(db.Model):
    """Contagem de estoque: tira uma 'foto' das quantidades e, ao aprovar, ajusta por movimentacao."""
    __tablename__ = 'almox_inventarios'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    codigo: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    descricao: Mapped[str] = mapped_column(String, nullable=True)
    escopo_tipo: Mapped[str] = mapped_column(String, default='TODOS')      # TODOS | ENDERECO | CATEGORIA
    escopo_valor: Mapped[str] = mapped_column(String, nullable=True)       # id do endereco ou nome da categoria
    cega: Mapped[bool] = mapped_column(Boolean, default=False)             # esconde a quantidade do sistema na contagem
    status: Mapped[str] = mapped_column(String, default='Aberto')          # Aberto | Concluído | Cancelado
    criado_por: Mapped[str] = mapped_column(String, nullable=True)
    criado_em: Mapped[str] = mapped_column(Text, default=lambda: datetime.now().isoformat())
    concluido_por: Mapped[str] = mapped_column(String, nullable=True)
    concluido_em: Mapped[str] = mapped_column(Text, nullable=True)
    observacao: Mapped[str] = mapped_column(Text, nullable=True)


class AlmoxInventarioItem(db.Model):
    __tablename__ = 'almox_inventario_itens'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inventario_id: Mapped[int] = mapped_column(ForeignKey('almox_inventarios.id'), nullable=False)
    produto_id: Mapped[int] = mapped_column(ForeignKey('almox_produtos.id'), nullable=False)
    quantidade_sistema: Mapped[int] = mapped_column(Integer, default=0)    # foto no momento da abertura
    quantidade_contada: Mapped[int] = mapped_column(Integer, nullable=True)
    contado_por: Mapped[str] = mapped_column(String, nullable=True)
    contado_em: Mapped[str] = mapped_column(Text, nullable=True)
    ajuste: Mapped[int] = mapped_column(Integer, nullable=True)            # diferenca aplicada na aprovacao
    observacao: Mapped[str] = mapped_column(Text, nullable=True)

    produto = db.relationship('AlmoxProduto', lazy='joined')

    __table_args__ = (db.UniqueConstraint('inventario_id', 'produto_id', name='uq_inventario_produto'),)


class AlmoxProdutoCodigo(db.Model):
    """Codigos de barras de um produto: varios do fabricante (um por embalagem/fornecedor) e o interno (EAN-13 prefixo 2).
    Um codigo pertence a um unico produto."""
    __tablename__ = 'almox_produto_codigos'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    produto_id: Mapped[int] = mapped_column(ForeignKey('almox_produtos.id'), nullable=False)
    codigo: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    origem: Mapped[str] = mapped_column(String, nullable=False, default='FABRICANTE')   # FABRICANTE ou INTERNO
    fornecedor: Mapped[str] = mapped_column(String, nullable=True)
    criado_por: Mapped[str] = mapped_column(String, nullable=True)
    criado_em: Mapped[str] = mapped_column(Text, nullable=True)


class AlmoxFornecedor(db.Model):
    __tablename__ = 'almox_fornecedores'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nome: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    documento: Mapped[str] = mapped_column(String, nullable=True)      # CNPJ/CPF
    contato: Mapped[str] = mapped_column(String, nullable=True)
    telefone: Mapped[str] = mapped_column(String, nullable=True)
    email: Mapped[str] = mapped_column(String, nullable=True)
    observacao: Mapped[str] = mapped_column(Text, nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=True, default=True)


class AlmoxRecebimento(db.Model):
    """Recebimento de mercadoria por nota fiscal: confere linha a linha e so entra no estoque ao concluir."""
    __tablename__ = 'almox_recebimentos'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    codigo: Mapped[str] = mapped_column(String, nullable=False, unique=True)      # REC-AAAAMMDD-NNN
    fornecedor_id: Mapped[int] = mapped_column(ForeignKey('almox_fornecedores.id'), nullable=True)
    documento: Mapped[str] = mapped_column(String, nullable=True)                  # numero da nota fiscal
    status: Mapped[str] = mapped_column(String, nullable=False, default='Aberto')  # Aberto, Concluído, Cancelado
    criado_por: Mapped[str] = mapped_column(String, nullable=True)
    criado_em: Mapped[str] = mapped_column(Text, nullable=True)
    concluido_por: Mapped[str] = mapped_column(String, nullable=True)
    concluido_em: Mapped[str] = mapped_column(Text, nullable=True)
    observacao: Mapped[str] = mapped_column(Text, nullable=True)

    fornecedor = db.relationship('AlmoxFornecedor', lazy='joined')


class AlmoxRecebimentoItem(db.Model):
    __tablename__ = 'almox_recebimento_itens'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recebimento_id: Mapped[int] = mapped_column(ForeignKey('almox_recebimentos.id'), nullable=False)
    produto_id: Mapped[int] = mapped_column(ForeignKey('almox_produtos.id'), nullable=False)
    quantidade_nota: Mapped[int] = mapped_column(Integer, nullable=True)           # o que a nota diz (opcional)
    quantidade_conferida: Mapped[int] = mapped_column(Integer, default=0)           # o que foi contado/bipado
    endereco_id: Mapped[int] = mapped_column(ForeignKey('almox_enderecos.id'), nullable=True)

    produto = db.relationship('AlmoxProduto', lazy='joined')
    endereco = db.relationship('AlmoxEndereco', lazy='joined')

    __table_args__ = (db.UniqueConstraint('recebimento_id', 'produto_id', name='uq_recebimento_produto'),)


# Índices de desempenho (lista única em banco_local.py). Aqui entram no desenho das tabelas, para a
# instalação nova já nascer com eles; o banco existente recebe pela migração de banco_local.py.
def _declarar_indices():
    from banco_local import INDICES_DE_DESEMPENHO
    for nome, tabela, colunas in INDICES_DE_DESEMPENHO:
        t = db.metadata.tables[tabela]
        Index(nome, *[t.c[c] for c in colunas])


_declarar_indices()
