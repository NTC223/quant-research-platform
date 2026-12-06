import { Suspense } from 'react';

import { OperatorExplorerContent } from '@/components/learn/operator-explorer-content';

export default function LearnOperatorsPage() {
  return (
    <Suspense fallback={null}>
      <OperatorExplorerContent />
    </Suspense>
  );
}
