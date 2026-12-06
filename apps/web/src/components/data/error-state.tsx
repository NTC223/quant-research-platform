import { Button } from '@/components/ui/button';
import { ApiError } from '@/lib/api/errors';

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) {
      return 'Phiên đăng nhập đã hết hạn. Hãy đăng nhập lại.';
    }
    if (error.status === 403) {
      return `Không đủ quyền: ${error.detail}`;
    }
    if (error.status === 404) {
      return `Không tìm thấy: ${error.detail}`;
    }
    return error.detail;
  }
  if (error instanceof Error) {
    return error.message;
  }
  return 'Yêu cầu thất bại';
}

export function ErrorState({
  error,
  onRetry,
}: {
  error: unknown;
  onRetry?: () => void;
}) {
  const retryable = !(error instanceof ApiError && error.status === 401);

  return (
    <div
      role="alert"
      className="flex flex-col items-center justify-center gap-3 py-12 text-center"
    >
      <p className="text-sm text-destructive">{messageOf(error)}</p>
      {onRetry && retryable ? (
        <Button variant="outline" size="sm" onClick={onRetry}>
          Thử lại
        </Button>
      ) : null}
    </div>
  );
}
