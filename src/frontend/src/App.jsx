import { BrowserRouter, Routes, Route, Link } from "react-router-dom";
import Dashboard from "./pages/Dashboard";
import Convert from "./pages/Convert";

function App() {
  return (
    <BrowserRouter>
      <div className="flex gap-4 p-4 bg-gray-800 text-white">
        <Link to="/">Dashboard</Link>
        <Link to="/convert">Convert</Link>
      </div>
      <Routes>
        <Route path="/" element={<Dashboard />} />
        <Route path="/convert" element={<Convert />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
