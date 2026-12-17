import { useState } from 'react'
import { Campo, Carregando, ErroCarga, FaixaNumeros, Formulario, Metrica, Modal, Pagina, Secao, Valor, Vazio } from '../componentes/ui'
import { del, get, patch, post, q } from '../lib/api'
import { useDados, useEstado } from '../lib/estado'
import { brl, data, nomeMes, valorCampo } from '../lib/formato'
import type { CapitalGiro as Item } from '../lib/tipos'

/** Capital de giro: lançamentos à parte das receitas. Cada um soma ao saldo do mês; não entra no dízimo. */
export function CapitalGiro() {
  const { mes } = useEstado()
  const { dados, erro, tentarDeNovo } = useDados(() => get<Item[]>(`/api/capital-giro${q({ mes })}`))
  const [form, setForm] = useState<{ item?: Item } | null>(null)
  const total = (dados ?? []).reduce((s, x) => s + x.valor, 0)

  return (
    <Pagina titulo="Capital de giro"
      descricao="Fica à parte das receitas e soma ao seu saldo. Não entra no dízimo e não vai para o mês seguinte.">
      {erro && !dados ? <ErroCarga mensagem={erro} tentarDeNovo={tentarDeNovo} /> : !dados ? <Carregando /> : (
        <>
          <FaixaNumeros>
            <Metrica rotulo={`Capital de giro em ${nomeMes(mes)}`} valor={brl(total)} tom="positivo"
              detalhe="Já somado ao saldo do mês" />
          </FaixaNumeros>
          <Secao titulo="Lançamentos"
            acoes={<button className="botao" onClick={() => setForm({})}>Novo capital de giro</button>}>
            {dados.length === 0 ? <Vazio>Nenhum capital de giro neste mês.</Vazio> : (
              <ul className="linhas">
                {dados.map((l) => (
                  <li key={l.id}>
                    <button className="linha" onClick={() => setForm({ item: l })}>
                      <span className="linha-principal">
                        <span className="linha-titulo">{l.descricao}</span>
                        <span className="linha-meta"><span>Lançado em {data(l.data_lancamento)}</span></span>
                      </span>
                      <Valor v={l.valor} tom="positivo" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Secao>
        </>
      )}
      <Modal titulo={form?.item ? 'Editar capital de giro' : 'Novo capital de giro'} aberto={form !== null}
        fechar={() => setForm(null)}>
        {form && <Campos key={form.item?.id ?? 'novo'} item={form.item} fechar={() => setForm(null)} />}
      </Modal>
    </Pagina>
  )
}

function Campos({ item, fechar }: { item?: Item; fechar: () => void }) {
  const { mes, atualizar, avisar, falhar } = useEstado()
  const [descricao, setDescricao] = useState(item?.descricao ?? '')
  const [valor, setValor] = useState(valorCampo(item?.valor))
  const [ocupado, setOcupado] = useState(false)

  const enviar = async () => {
    if (item) await patch(`/api/capital-giro/${item.id}`, { descricao, valor })
    else await post('/api/capital-giro', { descricao, valor, mes })
    await atualizar()
    fechar()
    avisar(item ? 'Capital de giro salvo.' : `Capital de giro lançado em ${nomeMes(mes)}.`)
  }

  const apagar = async () => {
    if (!item) return
    setOcupado(true)
    try {
      const { apagada } = await del<{ apagada: Item }>(`/api/capital-giro/${item.id}`)
      await atualizar()
      fechar()
      avisar(`Capital de giro apagado: ${item.descricao}.`,
        () => post('/api/capital-giro/recolocar', { linha: apagada }).then(() => undefined))
    } catch (e) {
      falhar(e)
      setOcupado(false)
    }
  }

  return (
    <Formulario enviar={enviar} extra={item && (
      <button type="button" className="botao perigo-texto" disabled={ocupado} onClick={apagar}>Apagar</button>
    )}>
      <Campo rotulo="Descrição">{(id) => (
        <input id={id} value={descricao} onChange={(e) => setDescricao(e.target.value)} required
          placeholder="Ex.: Reserva do mês" autoFocus={!item} />
      )}</Campo>
      <Campo rotulo="Valor">{(id) => (
        <input id={id} value={valor} onChange={(e) => setValor(e.target.value)} inputMode="decimal" required
          placeholder="R$ 0,00" />
      )}</Campo>
    </Formulario>
  )
}
