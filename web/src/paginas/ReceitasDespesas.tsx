import { useEffect, useState } from 'react'
import { FormLancamento } from '../componentes/formularios'
import { BarraLote, CaixaLinha, useSelecao } from '../componentes/selecao'
import { Abas, Barra, Carregando, ErroCarga, FaixaNumeros, Metrica, Pagina, Secao, Valor, Vazio, useConfirmar } from '../componentes/ui'
import { get, post, put, q } from '../lib/api'
import { useDados, useEstado } from '../lib/estado'
import { brl, data } from '../lib/formato'
import type { CapitalGiro as CapitalGiroDados, ConfigDizimo, Lancamento, Tabela } from '../lib/tipos'

export function ReceitasDespesas() {
  const { mes } = useEstado()
  const { dados, erro, tentarDeNovo } = useDados(async () => {
    const [receitas, despesas] = await Promise.all([
      get<Lancamento[]>(`/api/lancamentos/receitas${q({ mes })}`),
      get<Lancamento[]>(`/api/lancamentos/despesas${q({ mes })}`),
    ])
    return { receitas, despesas }
  })
  const [aba, setAba] = useState<Tabela>('despesas')
  const [form, setForm] = useState<{ tabela: Tabela; item?: Lancamento } | null>(null)

  const soma = (l: Lancamento[]) => l.reduce((s, x) => s + x.valor, 0)

  return (
    <Pagina titulo="Receitas e despesas" descricao="Lançamentos à parte dos cartões. Receitas são copiadas na virada.">
      {erro && !dados ? <ErroCarga mensagem={erro} tentarDeNovo={tentarDeNovo} /> : !dados ? <Carregando /> : (
        <>
          <FaixaNumeros>
            <Metrica rotulo="Receitas" valor={brl(soma(dados.receitas))} tom="positivo" />
            <Metrica rotulo="Despesas" valor={brl(soma(dados.despesas))} />
            <Metrica rotulo="Diferença" valor={brl(soma(dados.receitas) - soma(dados.despesas))}
              detalhe="Sem contar o cartão" />
          </FaixaNumeros>
          <div className="so-celular">
            <Abas opcoes={[{ valor: 'despesas', rotulo: 'Despesas' }, { valor: 'receitas', rotulo: 'Receitas' }]}
              valor={aba} mudar={setAba} />
          </div>
          <div className="colunas">
            {(['despesas', 'receitas'] as Tabela[]).map((t) => (
              <div key={t} className={aba === t ? '' : 'so-pc'}>
                <Lista tabela={t} itens={dados[t]} abrir={(item) => setForm({ tabela: t, item })} />
                {t === 'despesas' && <Dizimo recarregar={tentarDeNovo} />}
                {t === 'receitas' && <CapitalGiro recarregar={tentarDeNovo} />}
              </div>
            ))}
          </div>
        </>
      )}
      <FormLancamento key={form ? `${form.tabela}-${form.item?.id ?? 'novo'}` : 'nada'} aberto={form !== null}
        fechar={() => setForm(null)} tabela={form?.tabela ?? 'despesas'} lancamento={form?.item} />
    </Pagina>
  )
}

function Lista({ tabela, itens, abrir }: { tabela: Tabela; itens: Lancamento[]; abrir: (l?: Lancamento) => void }) {
  const { mes, nomeCategoria, avisar } = useEstado()
  const despesa = tabela === 'despesas'
  const selecao = useSelecao(`${mes}|${tabela}`)
  const lote = itens.map((l) => ({ id: l.id, valor: l.valor }))
  return (
    <Secao titulo={despesa ? 'Despesas' : 'Receitas'}
      acoes={(
        <div className="acoes-secao">
          <BarraLote tabela={tabela} itens={despesa ? ['despesa', 'despesas'] : ['receita', 'receitas']}
            selecao={selecao} visiveis={lote} />
          <button className="botao" onClick={() => abrir()}>{despesa ? 'Nova despesa' : 'Nova receita'}</button>
        </div>
      )}>
      {itens.length === 0 ? <Vazio>{despesa ? 'Nenhuma despesa neste mês.' : 'Nenhuma receita neste mês.'}</Vazio> : (
        <ul className="linhas">
          {itens.map((l) => (
            <li key={l.id} className={selecao.ativo ? `com-caixa${selecao.ids.has(l.id) ? ' marcada' : ''}` : undefined}>
              <CaixaLinha selecao={selecao} id={l.id} />
              <button className="linha" onClick={() => (selecao.ativo ? selecao.alternar(l.id) : despesa && ehDizimoAutomatico(l) ?
                avisar('O dízimo é calculado sozinho. Para mudar, use a seção Dízimo.') : abrir(l))}>
                <span className="linha-principal">
                  <span className="linha-titulo">{l.descricao}</span>
                  <span className="linha-meta">
                    {despesa && <span>{nomeCategoria(l.categoria_id)}</span>}
                    {l.recorrente ? <span className="etiqueta">Recorrente</span> : null}
                    {despesa && ehDizimoAutomatico(l) && <span className="etiqueta">Automático</span>}
                    {despesa && l.data_compra && <span>Em {data(l.data_compra)}</span>}
                    <span>Lançado em {data(l.data_lancamento)}</span>
                  </span>
                </span>
                <Valor v={l.valor} tom={despesa ? undefined : 'positivo'} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </Secao>
  )
}

/** Dízimo: automático (10% de todas as receitas) ou manual (outro percentual das receitas, ou um valor).
 *  Em qualquer modo o servidor mantém a despesa "Dízimo" na lista de Despesas, sozinho. */
const NOME_DIZIMO = 'Dízimo'
const ehDizimoAutomatico = (l: Lancamento) => l.descricao.trim() === NOME_DIZIMO

function Dizimo({ recarregar }: { recarregar: () => void }) {
  const { mes, avisar, atualizar } = useEstado()
  const { dados: config, erro, tentarDeNovo } = useDados(() => get<ConfigDizimo>(`/api/dizimo${q({ mes })}`))
  const [base, setBase] = useState<'receita' | 'valor'>('receita')
  const [percentual, setPercentual] = useState('10')
  const [valor, setValor] = useState('')
  const [falha, setFalha] = useState<string | null>(null)
  const [salvando, setSalvando] = useState(false)

  useEffect(() => {
    if (!config) return
    setBase(config.base)
    setPercentual(String(config.percentual).replace('.', ','))
    setValor(config.valor ? String(config.valor).replace('.', ',') : '')
  }, [config])

  const salvar = async (corpo: Record<string, unknown>, mensagem?: string) => {
    setSalvando(true)
    setFalha(null)
    try {
      await put('/api/dizimo', { mes, ...corpo })
      await atualizar()
      tentarDeNovo()
      recarregar()
      if (mensagem) avisar(mensagem)
    } catch (e) {
      setFalha(e instanceof Error ? e.message : String(e))
    } finally {
      setSalvando(false)
    }
  }

  const automatico = !config || config.modo === 'automatico'
  const porValor = !automatico && config?.base === 'valor'
  const pct = automatico ? 10 : config?.percentual ?? 10
  const comoCalculou = porValor
    ? 'Valor escolhido por você para este mês'
    : `${String(pct).replace('.', ',')}% de ${brl(config?.receitas ?? 0)} em receitas`

  return (
    <Secao titulo="Dízimo"
      descricao="Entra sozinho nas despesas, com o nome Dízimo. Você não precisa lançar.">
      {erro && !config ? <ErroCarga mensagem={erro} tentarDeNovo={tentarDeNovo} /> : (
        <>
          <div className="dizimo-config">
            <label className="dizimo-caixa">
              <input type="checkbox" checked={automatico} disabled={salvando}
                onChange={(e) => salvar(e.target.checked ? { modo: 'automatico' } : { modo: 'manual', base, percentual, valor })} />
              <span>
                <strong>Automático</strong>
                <span className="suave pequeno"> (10% de todas as receitas do mês)</span>
              </span>
            </label>
            {!automatico && (
              <form className="dizimo-manual" onSubmit={(e) => {
                e.preventDefault()
                salvar({ modo: 'manual', base, percentual, valor }, 'Dízimo atualizado.')
              }}>
                <label className="dizimo-opcao">
                  <input type="radio" name="dizimo-base" checked={base === 'receita'} onChange={() => setBase('receita')} />
                  <span>Pegar de toda a receita</span>
                  <input className="dizimo-numero" value={percentual} inputMode="decimal" aria-label="Percentual da receita"
                    disabled={base !== 'receita'} onChange={(e) => setPercentual(e.target.value)} />
                  <span>%</span>
                </label>
                <label className="dizimo-opcao">
                  <input type="radio" name="dizimo-base" checked={base === 'valor'} onChange={() => setBase('valor')} />
                  <span>Valor manual</span>
                  <input className="dizimo-numero" value={valor} inputMode="decimal" placeholder="R$ 0,00" aria-label="Valor manual do dízimo"
                    disabled={base !== 'valor'} onChange={(e) => setValor(e.target.value)} />
                </label>
                <button className="botao" disabled={salvando}>{salvando ? 'Salvando…' : 'Salvar dízimo'}</button>
              </form>
            )}
            {falha && <p className="erro-form" role="alert">{falha}</p>}
          </div>
          <ul className="linhas linhas-simples">
            <li className="linha">
              <span className="linha-principal">
                <span className="linha-titulo">Dízimo do mês</span>
                <span className="linha-meta"><span>{comoCalculou}</span></span>
              </span>
              <Valor v={config?.devido ?? 0} />
            </li>
          </ul>
        </>
      )}
    </Secao>
  )
}

/** Capital de giro: reserva separada da conta, com guardar e retirar em seções próprias. Nunca vira receita nem despesa. */
function CapitalGiro({ recarregar }: { recarregar: () => void }) {
  const { mes, avisar, atualizar } = useEstado()
  const { dados, erro, tentarDeNovo } = useDados(() => get<CapitalGiroDados>(`/api/capital-giro${q({ mes })}`))
  const [guardar, setGuardar] = useState('')
  const [retirar, setRetirar] = useState('')
  const [meta, setMeta] = useState('')
  const [falha, setFalha] = useState<string | null>(null)
  const [ocupado, setOcupado] = useState(false)
  const [perguntar, confirmacao] = useConfirmar()

  useEffect(() => {
    if (dados) setMeta(dados.meta ? String(dados.meta).replace('.', ',') : '')
  }, [dados])

  const executar = async (acao: () => Promise<unknown>, mensagem: string, depois?: () => void) => {
    setOcupado(true)
    setFalha(null)
    try {
      await acao()
      depois?.()
      tentarDeNovo()
      await atualizar()
      recarregar()
      avisar(mensagem)
    } catch (e) {
      setFalha(e instanceof Error ? e.message : String(e))
    } finally {
      setOcupado(false)
    }
  }

  const pendentes = (dados?.movimentos ?? []).filter((m) => m.tipo === 'retirada')

  return (
    <>
      {confirmacao}
      <Secao titulo="Capital de giro fixo"
        descricao="Reserva separada da sua conta, para quando você receber menos. Guardar desconta do saldo da conta; não aparece em receitas nem em despesas.">
        {erro && !dados ? <ErroCarga mensagem={erro} tentarDeNovo={tentarDeNovo} /> : (
          <>
            <form className="dizimo-manual capital-giro-form" onSubmit={(e) => {
              e.preventDefault()
              executar(() => put('/api/capital-giro/meta', { valor: meta || '0', mes }), 'Meta do capital de giro salva.')
            }}>
              <label className="dizimo-opcao">
                <span>Meu capital de giro fixo</span>
                <input className="dizimo-numero" value={meta} inputMode="decimal" placeholder="R$ 0,00"
                  aria-label="Capital de giro fixo (meta)" onChange={(e) => setMeta(e.target.value)} />
                <button className="botao" disabled={ocupado}>Salvar</button>
              </label>
            </form>
            {dados && dados.meta > 0 && (
              <div className="capital-giro-progresso">
                <Barra valor={dados.saldo} total={dados.meta} />
                <span className="suave pequeno">
                  {dados.falta > 0 ? `Faltam ${brl(dados.falta)} para chegar a ${brl(dados.meta)}` : `Meta de ${brl(dados.meta)} atingida`}
                </span>
              </div>
            )}
            <ul className="linhas linhas-simples">
              <li className="linha">
                <span className="linha-principal">
                  <span className="linha-titulo">Guardado</span>
                  <span className="linha-meta"><span>Fora da conta bancária</span></span>
                </span>
                <Valor v={dados?.saldo ?? 0} />
              </li>
            </ul>
            <form className="dizimo-manual capital-giro-form" onSubmit={(e) => {
              e.preventDefault()
              executar(() => post('/api/capital-giro/guardar', { valor: guardar, mes }),
                'Guardado: saiu do saldo da conta.', () => setGuardar(''))
            }}>
              <label className="dizimo-opcao">
                <input className="dizimo-numero" value={guardar} inputMode="decimal" placeholder="R$ 0,00"
                  aria-label="Quanto guardar no capital de giro" onChange={(e) => setGuardar(e.target.value)} />
                <button className="botao" disabled={ocupado || !guardar}>Guardar</button>
              </label>
            </form>
          </>
        )}
      </Secao>

      <Secao titulo="Retirar do capital de giro"
        descricao="O valor entra no saldo da sua conta e fica aqui como pendente, até você repor com o botão Pagar.">
        {dados && (
          <>
            <form className="dizimo-manual capital-giro-form" onSubmit={(e) => {
              e.preventDefault()
              executar(() => post('/api/capital-giro/retirar', { valor: retirar, mes }),
                'Retirado: entrou no saldo da conta.', () => setRetirar(''))
            }}>
              <label className="dizimo-opcao">
                <input className="dizimo-numero" value={retirar} inputMode="decimal" placeholder="R$ 0,00"
                  aria-label="Quanto retirar do capital de giro" onChange={(e) => setRetirar(e.target.value)} />
                <button className="botao" disabled={ocupado || !retirar}>Retirar</button>
              </label>
              {falha && <p className="erro-form" role="alert">{falha}</p>}
            </form>
            {pendentes.length === 0 ? <Vazio>Nada a repor.</Vazio> : (
              <>
                <p className="suave pequeno">A repor: {brl(dados.a_repor)}</p>
                <ul className="linhas linhas-simples">
                  {pendentes.map((m) => (
                    <li key={m.id} className="linha">
                      <span className="linha-principal">
                        <span className="linha-titulo">Retirado para a conta</span>
                        <span className="linha-meta"><span>{data(m.data)}</span></span>
                      </span>
                      <span className="num">{brl(m.valor)}</span>
                      <button type="button" className="botao" disabled={ocupado}
                        onClick={() => executar(() => post('/api/capital-giro/pagar', { id: m.id, mes }),
                          'Reposto: voltou para o capital de giro e saiu da conta.')}>
                        Pagar
                      </button>
                      <button type="button" className="botao" disabled={ocupado}
                        onClick={() => perguntar(`Deseja realmente excluir a retirada de ${brl(m.valor)}? Ela será apagada de vez e o valor não volta para o guardado.`, async () => {
                          await post('/api/capital-giro/excluir', { id: m.id, mes })
                          tentarDeNovo()
                          await atualizar()
                          recarregar()
                          avisar('Retirada excluída.')
                        }, 'Excluir')}>
                        Excluir
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </>
        )}
      </Secao>
    </>
  )
}
