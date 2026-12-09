import { ProjectDetailWorkspace } from "@/components/ProjectDetailWorkspace";

export default async function ProjectDetailPage({
  params,
}: {
  params: Promise<{ projectId: string }>;
}) {
  const { projectId } = await params;
  return <ProjectDetailWorkspace projectId={projectId} />;
}
