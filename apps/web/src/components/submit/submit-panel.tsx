'use client';

import { GateTable } from '@/components/submit/gate-table';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { useSubmission, useSubmitAlpha } from '@/lib/api/queries/submission';

export interface SubmitPanelProps {
  alphaId: number;
}

const STATUS_LABELS: Record<string, string> = {
  os_testing: 'Đang chạy OS',
  decommissioned: 'Đã dừng',
};

export function SubmitPanel({ alphaId }: SubmitPanelProps) {
  const { data, isLoading, isError, error } = useSubmission(alphaId);
  const submitMutation = useSubmitAlpha();

  if (isLoading) {
    return (
      <Card className="rounded-lg border">
        <CardContent className="p-6 text-sm text-muted-foreground">
          Đang tải thông tin kiểm duyệt...
        </CardContent>
      </Card>
    );
  }

  if (isError || error) {
    const errorMessage =
      error instanceof Error
        ? error.message
        : typeof error === 'string'
          ? error
          : 'Không thể tải thông tin kiểm duyệt.';

    return (
      <Card className="rounded-lg border">
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-4">
          <div>
            <CardTitle className="text-base">Kiểm duyệt & Nộp (Submission)</CardTitle>
            <CardDescription className="flex items-center gap-2 pt-1">
              <span>Trạng thái:</span>
              <Badge variant="destructive">Lỗi</Badge>
            </CardDescription>
          </div>
        </CardHeader>
        <CardContent>
          <div
            data-testid="submit-error"
            role="alert"
            className="flex items-center gap-3 rounded-md border border-destructive/20 bg-destructive/10 p-4 text-destructive"
          >
            <div>
              <div className="text-sm font-medium">Không thể tải thông tin kiểm duyệt</div>
              <div className="text-xs text-muted-foreground">{errorMessage}</div>
            </div>
          </div>
        </CardContent>
      </Card>
    );
  }

  const status = data?.status ?? 'simulated';
  const validationResult = data?.validation_result ?? null;

  const hasResult = validationResult !== null;
  const isSubmitted = status === 'submitted' && !hasResult;
  const isSubmitDisabled = status !== 'simulated' || submitMutation.isPending;

  const handleSubmit = () => {
    submitMutation.mutate(alphaId);
  };

  const mutationError = submitMutation.error as unknown;
  const mutationErrorMessage =
    mutationError instanceof Error
      ? mutationError.message
      : typeof mutationError === 'string'
        ? mutationError
        : 'Nộp kiểm duyệt thất bại. Vui lòng thử lại.';

  return (
    <Card className="rounded-lg border">
      <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-4">
        <div>
          <CardTitle className="text-base">Kiểm duyệt & Nộp (Submission)</CardTitle>
          <CardDescription className="flex items-center gap-2 pt-1">
            <span>Trạng thái:</span>
            <Badge
              variant={
                status === 'submitted' || status === 'os_testing'
                  ? 'warning'
                  : status === 'decommissioned'
                    ? 'destructive'
                    : hasResult
                      ? 'default'
                      : 'outline'
              }
            >
              {STATUS_LABELS[status] ?? status}
            </Badge>
          </CardDescription>
        </div>
        <Button
          data-testid="submit-button"
          disabled={isSubmitDisabled}
          onClick={handleSubmit}
        >
          {submitMutation.isPending ? 'Đang xử lý...' : 'Nộp kiểm duyệt'}
        </Button>
      </CardHeader>
      <CardContent className="space-y-4">
        {submitMutation.isError && (
          <div
            data-testid="submit-mutation-error"
            role="alert"
            className="rounded-md border border-destructive/20 bg-destructive/10 p-3 text-sm text-destructive"
          >
            {mutationErrorMessage}
          </div>
        )}

        {isSubmitted && (
          <div
            data-testid="submit-running"
            className="flex items-center gap-3 rounded-md border border-amber-200 bg-amber-50 p-4 text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200"
          >
            <div>
              <div className="text-sm font-medium">Đã nộp, chờ hệ thống xử lý</div>
              <div className="text-xs text-muted-foreground">
                Alpha đã được ghi nhận. Hệ thống sẽ chạy kiểm tra Out-of-Sample và tương quan với pool ở các bước sau.
              </div>
            </div>
          </div>
        )}

        {hasResult && validationResult && (
          <div className="space-y-4">
            <div
              data-testid="submit-decision"
              className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-md bg-muted p-3 text-sm"
            >
              <div>
                <span className="text-muted-foreground">Phán quyết: </span>
                <span className="font-semibold">{validationResult.decision}</span>
              </div>
              {validationResult.reason && (
                <div>
                  <span className="text-muted-foreground">Lý do: </span>
                  <code className="rounded bg-background px-1.5 py-0.5 font-mono text-xs">
                    {validationResult.reason}
                  </code>
                </div>
              )}
            </div>
            <GateTable result={validationResult} os_visible={data?.os_visible ?? false} />
          </div>
        )}

        {!isSubmitted && !hasResult && (
          <p className="text-sm text-muted-foreground">
            Alpha chưa được nộp để kiểm duyệt. Bấm &ldquo;Nộp kiểm duyệt&rdquo; để kiểm tra các cổng Out-of-Sample và Tương quan.
          </p>
        )}
      </CardContent>
    </Card>
  );
}
