"""汇总 30 份评测集数据（7 类合同）"""
from evaluation.data import labor, lease, sale, service, nda, loan, partnership

DATASET = (
    labor.DATA
    + lease.DATA
    + sale.DATA
    + service.DATA
    + nda.DATA
    + loan.DATA
    + partnership.DATA
)
