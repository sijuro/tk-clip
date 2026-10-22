import { BrowserRouter, Route, Routes } from "react-router-dom";
import { CampaignProvider } from "./store/CampaignStore";
import { Layout } from "./components/Layout";
import { Dashboard } from "./pages/Dashboard";
import { Campaigns } from "./pages/Campaigns";
import { CampaignDetail } from "./pages/CampaignDetail";
import { NewCampaign } from "./pages/NewCampaign";
import { Agenda } from "./pages/Agenda";
import { NotFound } from "./pages/NotFound";

export default function App() {
  return (
    <CampaignProvider>
      <BrowserRouter>
        <Layout>
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/campaigns" element={<Campaigns />} />
            <Route path="/campaigns/new" element={<NewCampaign />} />
            <Route path="/campaigns/:campaignId" element={<CampaignDetail />} />
            <Route path="/agenda" element={<Agenda />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </Layout>
      </BrowserRouter>
    </CampaignProvider>
  );
}
