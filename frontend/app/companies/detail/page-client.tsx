'use client';

import { useSearchParams, useRouter } from 'next/navigation';
import CompanyDetails from '@/components/companies/CompanyDetails';
import ProtectedLayout from '@/components/ProtectedLayout';
import { Button, EmptyState } from '@/components/ui';

export default function CompanyDetailPage() {
  const searchParams = useSearchParams();
  const companyId = searchParams.get('id');
  const router = useRouter();

  if (!companyId) {
    return (
      <ProtectedLayout>
        <div className="max-w-4xl mx-auto space-y-6">
          <Button
            variant="ghost"
            onClick={() => router.push('/companies')}
            className="text-gray-600 hover:text-gray-900"
          >
            ← Back to Companies
          </Button>
          <EmptyState
            title="Company not found"
            description="The company link is missing an id."
          />
        </div>
      </ProtectedLayout>
    );
  }

  return <CompanyDetails id={companyId} />;
}
