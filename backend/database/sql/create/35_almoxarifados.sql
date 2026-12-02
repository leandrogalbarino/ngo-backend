create view ORCAMENTO.V_ALMOXARIFADOS as
select *
from bee.ALMOXARIFADOS;

comment on table V_ALMOXARIFADOS is 'Saldo dos almoxarifados. Atualizado diariamente a partir do banco de produção. View a partir do banco bee.';