import { formatMetric } from '@/components/data/format';
import { Badge } from '@/components/ui/badge';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import type { ValidationResult } from '@/lib/api/queries/submission';

export interface GateTableProps {
  result?: ValidationResult | null;
  os_visible: boolean;
}

type CheckStatus = 'pass' | 'fail' | 'pending';

function GateBadge({ status }: { status: CheckStatus | string }) {
  if (status === 'pass') {
    return <Badge variant="success">Đạt</Badge>;
  }
  if (status === 'fail') {
    return <Badge variant="destructive">Trượt</Badge>;
  }
  if (status === 'pending') {
    return <Badge variant="outline">OS pending</Badge>;
  }
  return <Badge variant="outline">{status}</Badge>;
}

export function GateTable({ result, os_visible }: GateTableProps) {
  const isOsVisible = os_visible === true;
  const checks = result?.checks ?? [];
  const os = result?.os;
  const hasOsSummary = isOsVisible && Boolean(os && ('sharpe_60' in os || os.sharpe_60 !== undefined));

  return (
    <div className="space-y-4">
      <div data-testid="gate-table" className="rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-[180px]">Cổng kiểm duyệt</TableHead>
              <TableHead className="w-[110px]">Kết quả</TableHead>
              <TableHead>Giá trị đo được</TableHead>
              <TableHead>Ngưỡng lúc chạy</TableHead>
              <TableHead className="w-[300px]">Ghi chú</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {checks.length === 0 ? (
              <TableRow>
                <TableCell colSpan={5} className="text-center text-sm text-muted-foreground">
                  Chưa có kết quả kiểm duyệt
                </TableCell>
              </TableRow>
            ) : (
              checks.map((c) => {
                const isStage2 = c.stage === 2;
                const isHidden = isStage2 && !isOsVisible;
                const effectiveStatus: CheckStatus = isHidden ? 'pending' : (c.status as CheckStatus);

                let valueText = '—';
                if (!isHidden && typeof c.value === 'number') {
                  valueText = formatMetric(c.value);
                }

                let thresholdText = '—';
                if (!isHidden && typeof c.threshold === 'number') {
                  thresholdText = formatMetric(c.threshold);
                }

                let note = '—';
                if (isHidden) {
                  note = 'Kết quả OS hiện khi đạt hạng Gold (trên 10.000 điểm Challenge).';
                } else if (c.detail && typeof c.detail === 'object' && Object.keys(c.detail).length > 0) {
                  if (c.detail.against != null) {
                    note = `So với #${c.detail.against}`;
                  } else if (c.detail.trigger != null) {
                    note = `Trigger #${c.detail.trigger}${c.detail.day ? ` ngày ${c.detail.day}` : ''}`;
                  }
                }

                const rowTestId =
                  c.name === 'OS_SHARPE' || (isStage2 && checks.filter((x) => x.stage === 2).length === 1)
                    ? 'gate-os'
                    : `gate-${c.name.toLowerCase()}`;

                return (
                  <TableRow
                    key={`${c.stage}-${c.name}`}
                    data-testid={rowTestId}
                    data-passed={effectiveStatus}
                  >
                    <TableCell className="font-medium">{c.name}</TableCell>
                    <TableCell>
                      <GateBadge status={effectiveStatus} />
                    </TableCell>
                    <TableCell>{valueText}</TableCell>
                    <TableCell>{thresholdText}</TableCell>
                    <TableCell className="text-xs text-muted-foreground">{note}</TableCell>
                  </TableRow>
                );
              })
            )}
          </TableBody>
        </Table>
      </div>

      {hasOsSummary && os && (
        <div data-testid="os-summary" className="space-y-2">
          <div className="text-sm font-semibold text-foreground">OS Summary</div>
          <div className="rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Sharpe 60</TableHead>
                  <TableHead>Sharpe 125</TableHead>
                  <TableHead>Sharpe 250</TableHead>
                  <TableHead>Sharpe 500</TableHead>
                  <TableHead>OS/IS Ratio</TableHead>
                  <TableHead>Pre-Close Sharpe</TableHead>
                  <TableHead>Pre-Close Ratio</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow data-testid="os-summary-row">
                  <TableCell>{formatMetric(os.sharpe_60)}</TableCell>
                  <TableCell>{formatMetric(os.sharpe_125)}</TableCell>
                  <TableCell>{formatMetric(os.sharpe_250)}</TableCell>
                  <TableCell>{formatMetric(os.sharpe_500)}</TableCell>
                  <TableCell>{formatMetric(os.os_is_ratio)}</TableCell>
                  <TableCell>{formatMetric(os.pre_close_sharpe)}</TableCell>
                  <TableCell>{formatMetric(os.pre_close_ratio)}</TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </div>
        </div>
      )}
    </div>
  );
}
